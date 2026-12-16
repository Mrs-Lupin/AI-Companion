"""Optional primary-gateway embeddings and deterministic lexical matching."""
import asyncio
import math
import re
from time import perf_counter

import httpx

from ..services.telemetry_service import estimate_tokens, record_event


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    norm = math.sqrt(sum(x*x for x in a)) * math.sqrt(sum(x*x for x in b))
    return sum(x*y for x, y in zip(a, b)) / norm if norm else 0.0


def char_ngrams(text: str) -> set[str]:
    text = text.casefold()
    clean = re.sub(r"[\W_]+", "", text)
    grams = {clean[i:i+2] for i in range(len(clean)-1)}
    grams.update(re.findall(r"[a-z0-9]+", text))
    grams.update(re.findall(r"(?=([\u3400-\u9fff]{3}))", clean))
    return grams


def ngram_similarity(query: str, target: str) -> float:
    grams = char_ngrams(query)
    return len(grams & char_ngrams(target)) / max(3, min(len(grams), 14))


async def embed_texts(cfg, texts: list[str], *, kind="embedding", session_id=None) -> list[list[float]] | None:
    if not cfg.api_key or not cfg.embedding_model or not texts:
        return None
    started, status = perf_counter(), "error"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(3.5, connect=1.5)) as client:
            response = await asyncio.wait_for(client.post(
                cfg.base_url.rstrip("/") + "/embeddings",
                headers={"Authorization": "Bearer " + cfg.api_key},
                json={"model": cfg.embedding_model, "input": texts}), timeout=3.5)
            response.raise_for_status()
            body = response.json()
        output = body.get("output")
        if isinstance(output, dict) and isinstance(output.get("embeddings"), list):
            items, field = output["embeddings"], "text_index"
        else:
            items, field = body["data"], "index"
        if not isinstance(items, list) or len(items) != len(texts):
            return None
        indexed = sorted(enumerate(items), key=lambda pair: pair[1].get(field, pair[0]))
        vectors = []
        for expected, (i, item) in enumerate(indexed):
            vec = item["embedding"]
            if (item.get(field, i) != expected or not isinstance(vec, list) or not vec
                    or not all(type(v) in (int, float) and math.isfinite(v) for v in vec)):
                return None
            vectors.append(vec)
        status = "ok"
        return vectors
    except (httpx.HTTPError, httpx.InvalidURL, TimeoutError, ValueError, OverflowError,
            KeyError, AttributeError, TypeError, RecursionError):
        return None
    finally:
        record_event(cfg, kind=kind, session_id=session_id, provider_url=cfg.base_url,
                     model=cfg.embedding_model, status=status, latency_ms=round((perf_counter() - started) * 1000),
                     prompt_tokens=estimate_tokens(texts))
