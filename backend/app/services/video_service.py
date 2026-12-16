"""AI Gateway video jobs. Keep network waits outside SQLite transactions."""
import asyncio
import base64
import re
from dataclasses import dataclass, field
from io import BytesIO
from time import perf_counter
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx
from fastapi import HTTPException
from PIL import Image

from .. import config, db
from . import wallet_service
from . import telemetry_service as telemetry
from .polaroid_service import gemini_root, image_key, portrait, tavern_image_root

POLL_INTERVAL_SECONDS = 10.0
MAX_POLLS = 60
MAX_VIDEO_BYTES = 40 * 1024 * 1024
_active_polls: set[str] = set()
_tasks: set[asyncio.Task] = set()


def video_root(cfg) -> str | None:
    return gemini_root(cfg) or tavern_image_root(cfg)


def video_configured(cfg) -> bool:
    return bool(video_root(cfg) and image_key(cfg) and cfg.video_model.strip())


def frame_data_uri(character, image_url: str | None = None) -> tuple[str, str] | None:
    src = image_url or ""
    try:
        if match := re.fullmatch(r"/api/uploads/((?:photo|card)_[a-f0-9]{32}\.(?:png|jpg|webp))", src):
            path = config.uploads_dir() / match.group(1)
            if path.is_symlink() or not path.is_file():
                return None
            raw = path.read_bytes()
        elif src.startswith("data:image/") and not src.startswith("data:image/svg+xml"):
            raw = base64.b64decode(src.partition(",")[2], validate=True)
        elif reference := portrait(character):
            raw = base64.b64decode(reference["data"], validate=True)
        else:
            return None
        with Image.open(BytesIO(raw)) as source:
            if source.width * source.height > 16_000_000:
                return None
            img = source.convert("RGB")
            img.thumbnail((720, 960))
            buf = BytesIO()
            img.save(buf, format="JPEG", quality=88)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii"), "image/jpeg"
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def build_video_prompt(character, session=None, scene_text="", custom_note=None) -> str:
    if session is None:
        return ("电影级角色动态立绘封面，严格保持参考图中人物五官、发型与画风一致。"
                f"{character['visual_anchor']}。人物轻轻呼吸，目光深邃望向镜头，背景光影微妙闪烁，"
                "无缝呼吸感动态肖像，无文字无水印。")
    return ("电影级写实微动态特写，严格保持参考图中人物五官、脸型、发型与画风一致。"
            f"场景：{session['current_location']}，衣着：{session['character_outfit']}，神态：{session['current_mood']}。"
            "人物自然呼吸，眼神微动看向镜头，光影与发丝衣角随微风轻轻流动，运镜平稳克制，无文字无字幕无水印。"
            + (custom_note or scene_text or "")[:140])


def _upstream_video_error(exc: Exception, cfg) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        message = f"视频任务提交失败：HTTP {exc.response.status_code}"
        try:
            body = exc.response.json()
        except ValueError:
            return message
        if not isinstance(body, dict):
            return message
        error = body.get("error")
        if isinstance(error, dict):
            error = error.get("message")
        detail = (error if isinstance(error, str) else None) or body.get("message") or body.get("detail")
        clean = (telemetry.scrub(str(detail or ""), cfg) or "")[:160]
        return message + (f" ({clean})" if clean else "")
    if isinstance(exc, httpx.TimeoutException):
        return "视频任务提交失败：上游网关响应超时，请稍后重试"
    return "视频任务提交失败：网关网络连接异常，请稍后重试"


async def _submit_tavern_video(cfg, root, prompt, frame) -> tuple[str, str]:
    model = cfg.video_model.strip()
    if model.lower() == "grok-video-3.5":
        model = "gk-video-3.5"
    payload = dict(model=model, prompt=prompt, seconds="5")
    if model.lower().startswith("minimax"):
        payload.update(resolution="768P", aspect_ratio="9:16")
        if frame:
            payload.update(mode="shouweizhen", images=[frame[0]])
    else:
        if not frame:
            raise HTTPException(422, "当前公网视频模型需要角色立绘或拍立得首帧图")
        payload.update(resolution="720p", aspect_ratio="2:3", images=[frame[0]])
    headers = {"Authorization": f"Bearer {image_key(cfg)}"}
    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            for attempt in range(3):
                try:
                    res = await client.post(f"{root}/videos", headers=headers, json=payload)
                    res.raise_for_status()
                    break
                except httpx.HTTPStatusError as exc:
                    if attempt == 2 or exc.response.status_code not in {429, 500, 502, 503, 504}:
                        raise
                except httpx.TransportError:
                    if attempt == 2:
                        raise
                await asyncio.sleep(1.2 * (attempt + 1))
            body = res.json()
        task_id = body.get("id") or (body.get("data") or {}).get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise HTTPException(502, "视频任务提交失败：网关未返回任务编号")
        return "tavern_videos", task_id.strip()
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        raise HTTPException(502, _upstream_video_error(exc, cfg)) from exc


async def submit_gateway_video(cfg, prompt: str, frame: tuple[str, str] | None) -> tuple[str, str]:
    if not video_configured(cfg):
        raise HTTPException(422, "当前未配置支持视频生成的 AI Gateway 服务地址与密钥")
    if troot := tavern_image_root(cfg):
        return await _submit_tavern_video(cfg, troot, prompt, frame)
    root, model = gemini_root(cfg), cfg.video_model.strip()
    headers = {"Authorization": f"Bearer {image_key(cfg)}"}
    ratio = "adaptive" if frame else "3:4"
    happywan = model.lower().startswith("happywan")
    if happywan:
        url = f"{root}/api/v1/services/aigc/video-generation/video-synthesis"
        headers["X-DashScope-Async"] = "enable"
        inp = {"prompt": prompt}
        if frame:
            inp["media"] = [{"type": "first_frame", "url": frame[0]}]
        payload = dict(model=model, input=inp, parameters=dict(
            reference_task_type="auto", resolution="720P", ratio=ratio, duration=5,
            audio=cfg.video_audio, watermark=False))
    else:
        url = f"{root}/v1/videos/generations"
        payload = dict(model=model, generationMode="image_to_video" if frame else "text_to_video",
                       prompt=prompt, durationSeconds=5, aspectRatio=ratio, resolution="720p",
                       generateAudio=cfg.video_audio, watermark=False)
        if frame:
            payload["materialList"] = [dict(type="image", role="first_frame", value=frame[0], mimeType=frame[1])]
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.post(url, headers=headers, json=payload)
            res.raise_for_status()
            body = res.json()
        if happywan:
            task_id = (body.get("output") or {}).get("task_id")
        else:
            task_id = body.get("success") is True and (body.get("data") or {}).get("taskId")
        if not isinstance(task_id, str) or not task_id.strip():
            reason = telemetry.scrub(str(body.get("message") or "未知网关错误"), cfg)
            raise HTTPException(502, f"视频任务提交失败：{reason}")
        return ("happywan" if happywan else "unified"), task_id
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        raise HTTPException(502, _upstream_video_error(exc, cfg)) from exc


async def query_gateway_video(client, root, key, protocol, task_id) -> dict:
    headers = {"Authorization": f"Bearer {key}"}
    if protocol == "tavern_videos":
        res = await client.get(f"{root}/videos/{quote(task_id, safe='')}", headers=headers)
        res.raise_for_status()
        body = res.json()
        data = body.get("data") or {}
        status = str(body.get("status") or data.get("status") or "").lower()
        if status in ("completed", "succeeded", "success"):
            url = body.get("url") or body.get("video_url") or data.get("url")
            if isinstance(url, str) and url.strip():
                return dict(state="ready", url=url.strip(), tokens=0)
            return dict(state="failed", error="视频生成完成但未返回有效下载链接")
        if status in ("queued", "pending", "running", "in_progress", "processing", "submitted"):
            return dict(state="running")
        error = body.get("error")
        message = error.get("message") if isinstance(error, dict) else error
        return dict(state="failed", error=message or body.get("message") or "视频生成失败")
    if protocol == "happywan":
        res = await client.get(f"{root}/api/v1/tasks/{quote(task_id, safe='')}", headers=headers)
        res.raise_for_status()
        data = res.json().get("output") or {}
        status = data.get("task_status")
        if status == "SUCCEEDED":
            return dict(state="ready", url=data.get("video_url"), tokens=0)
        error = data.get("message") or data.get("code")
    else:
        res = await client.post(f"{root}/v1/videos/tasks/query", headers=headers, json={"taskId": task_id})
        res.raise_for_status()
        body = res.json()
        data = body.get("data") or {}
        status = data.get("status")
        if status == "SUCCESS":
            url = data.get("videoUrl") or (data.get("videos") or [{}])[0].get("url")
            usage = data.get("usage") or {}
            return dict(state="ready", url=url, tokens=int(usage.get("totalTokens") or usage.get("completionTokens") or 0))
        error = data.get("error")
        error = (error.get("message") if isinstance(error, dict) else data.get("errorMsg")) or body.get("message")
    if status in ("PENDING", "RUNNING"):
        return dict(state="running")
    return dict(state="failed", error=error or "视频生成失败")


def _persist_mp4(raw):
    dest = config.uploads_dir() / f"video_{uuid4().hex}.mp4"
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_suffix(".tmp")
    try:
        temp.write_bytes(raw)
        temp.replace(dest)
    finally:
        temp.unlink(missing_ok=True)
    return f"/api/uploads/{dest.name}"


async def download_mp4(client, url: str) -> str:
    parts = urlsplit(url or "")
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("Invalid video URL")
    timeout = httpx.Timeout(90.0, connect=10.0)
    for attempt in range(2):
        raw = bytearray()
        try:
            async with client.stream("GET", url, follow_redirects=True, timeout=timeout) as res:
                res.raise_for_status()
                async for chunk in res.aiter_bytes(65536):
                    if len(raw) + len(chunk) > MAX_VIDEO_BYTES:
                        raise ValueError("Video too large")
                    raw.extend(chunk)
                if len(raw) <= 4 or not (b"ftyp" in raw[:32] or res.headers.get("content-type", "").startswith("video/")):
                    raise ValueError("Invalid MP4")
            break
        except httpx.TransportError:
            if attempt:
                raise
    return await asyncio.to_thread(_persist_mp4, raw)


@dataclass
class VideoJob:
    cfg: config.Settings
    user_id: str
    character_id: str
    session_id: str | None = None
    moment_id: str | None = None
    started: float = field(default_factory=perf_counter)
    prompt_tokens: int = 0
    credit_receipt: dict | None = None

    def record(self, error=None, tokens=0):
        telemetry.record_event(
            self.cfg, kind="video", provider_url=video_root(self.cfg) or "offline", model=self.cfg.video_model,
            status="error" if error else "ok", latency_ms=round((perf_counter() - self.started) * 1000),
            prompt_tokens=self.prompt_tokens, completion_tokens=tokens, user_id=self.user_id,
            session_id=self.session_id, character_id=self.character_id, error_detail=error)

    async def submit(self, prompt, character, image_url=None):
        try:
            self.prompt_tokens = telemetry.estimate_tokens(prompt)
            frame = await asyncio.to_thread(frame_data_uri, character, image_url)
            return await submit_gateway_video(self.cfg, prompt, frame)
        except BaseException as exc:
            wallet_service.refund_receipt(self.credit_receipt, "动态影像提交失败自动退回")
            self.record(exc.detail if isinstance(exc, HTTPException) else type(exc).__name__)
            raise

    def start(self, protocol, task_id):
        if task_id in _active_polls:
            self.finish(task_id, None, "网关返回了重复的任务编号，请重试")
            raise HTTPException(502, "网关返回了重复的任务编号，请重试")
        _active_polls.add(task_id)
        poll = self.poll(protocol, task_id)
        try:
            task = asyncio.create_task(poll)
        except BaseException:
            poll.close()
            _active_polls.discard(task_id)
            self.finish(task_id, None, "动态影像任务启动失败，请重试")
            raise

        def completed(done):
            _tasks.discard(done)
            # A task cancelled before its first instruction never reaches poll's finally.
            if done.cancelled() and task_id in _active_polls:
                _active_polls.discard(task_id)
                self.finish(task_id, None, "动态影像生成已中断，请重试")

        _tasks.add(task)
        task.add_done_callback(completed)

    def finish(self, task_id, url, error):
        if not url:
            wallet_service.refund_receipt(self.credit_receipt, "动态影像生成失败自动退回")
        with db.connect(write=True) as conn:
            status = "ready" if url else "failed"
            if self.moment_id:
                changed = conn.execute(
                    """UPDATE moments SET video_url=?, video_status=?, video_error=?
                       WHERE id=? AND session_id=? AND video_task_id=?""",
                    (url, status, error, self.moment_id, self.session_id, task_id))
                if url and changed.rowcount:
                    # The chat version must stay valid while a turn is streaming.
                    db.update(conn, "sessions", self.session_id, dict(active_video_url=url))
            else:
                conn.execute("""UPDATE characters SET cover_video_url=COALESCE(?,cover_video_url),
                                cover_video_status=?, cover_video_error=? WHERE id=? AND cover_video_task_id=?""",
                             (url, status, error, self.character_id, task_id))

    async def poll(self, protocol, task_id):
        url, tokens, error = None, 0, "动态影像生成超时，请重试"
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                for _ in range(MAX_POLLS):
                    await asyncio.sleep(POLL_INTERVAL_SECONDS)
                    try:
                        result = await query_gateway_video(client, video_root(self.cfg), image_key(self.cfg),
                                                           protocol, task_id)
                    except httpx.TransportError:
                        continue
                    if result["state"] == "running":
                        continue
                    if result["state"] == "ready":
                        tokens = result["tokens"]
                        url = await download_mp4(client, result["url"])
                        error = None
                    else:
                        error = telemetry.scrub(str(result["error"]), self.cfg)[:200]
                    break
        except asyncio.CancelledError:
            error = "动态影像生成已中断，请重试"
            raise
        except Exception:
            # HTTP exceptions can contain upstream signed URLs.
            error = "动态影像查询或下载失败，请重试"
        finally:
            _active_polls.discard(task_id)
            self.finish(task_id, url, error)
            self.record(error, tokens)
