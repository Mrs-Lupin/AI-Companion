# Velvet 绮幕 · 开放式互动小说

绮幕是一款在本地运行的中文剧情沙盒。故事只设定人物前史、道具和开场冲突。接下来去哪里、信任谁、彼此成为什么样的人，都由你和 AI 在对话中一起写。Next.js 提供探索页和剧场，FastAPI 把角色、分支、线索和回忆保存在 SQLite 中。安装好依赖后，无需密钥即可体验三部内置故事。

## 启动

准备 Python 3.14、Node.js 22 和 npm。在项目根目录运行

```sh
./start.sh
```

首次启动会创建 Python 虚拟环境并联网安装缺少的依赖。后端就绪后打开 [探索页](http://127.0.0.1:3000)。[API 文档](http://127.0.0.1:8000/docs) 可查看请求与响应。按 Ctrl+C 关闭两个服务。端口 3000 和 8000 需空闲。

点「立即入戏」，用灯泡获取接戏灵感。可以问陆沉舟的胃药、谢凛的怀表或凯尔的草莓罐头，也可以直接提出自己的想法。点「最近入戏」恢复进度，加号菜单可开新局或创建平行分支。

## 羁绊里程碑

| 关系变化 | 首次触发条件 | 收藏 |
| --- | --- | --- |
| 试探动摇期 | 好感度达到 26 或发现 2 条不同的秘密 | 一篇《今夜私密手记》 |
| 破冰沦陷期 | 好感度达到 55 或发现 3 条不同的秘密 | 新手记和一张纪念拍立得 |

每个里程碑在同一条故事线中只记录一次。角色用第一人称回望刚才的对话。配置对话密钥后由模型撰写，离线或生成失败时会用最近的台词和行动、地点、衣着及已发现的秘密在本地写成手记。金色提示出现时可以继续对话，也可以点「查看手记」。随时打开「羁绊手账」即可重读手记、翻看相册。分支只继承分岔时已有的回忆。

## 可选的云端模型

点击探索页顶部的模型状态。使用 OpenRouter 时，保留以下预填值，粘贴对话 API Key 并保存即可。图像服务使用独立密钥。

| 配置项 | 建议值 |
| --- | --- |
| 对话 Base URL | `https://openrouter.ai/api/v1` |
| 标准 / Limitless | `deepseek/deepseek-chat` / `anthracite-org/magnum-v4-72b` |
| 快速辅助 | `google/gemini-2.5-flash` |
| 图像 Base URL | `https://api.siliconflow.cn/v1` |
| 图像模型 | `black-forest-labs/FLUX.1-Kontext-dev` 或 `black-forest-labs/FLUX.1-schnell` |

模型名、权限与费用以服务商为准。状态显示密钥是否已配置。对话请求失败时后端可尝试备用模型或内置剧情，图像失败时使用本地 SVG。图像端点需兼容 `/images/generations`，返回 `data[0].url` 或 `data[0].b64_json`。云端图片链接可能过期。

也可复制 `backend/.env.example` 为 `backend/.env`，填写 `API_KEY`、`BASE_URL`、`RP_STANDARD_MODEL`、`RP_LIMITLESS_MODEL`、`UTILITY_FAST_MODEL` 及 `IMAGE_API_KEY`、`IMAGE_BASE_URL`、`IMAGE_MODEL`。页面保存的设置优先于环境变量和文件。留空保留已有密钥，勾选「清除」可关闭云端服务。更换服务地址时需重新填密钥。切勿将密钥写入前端环境变量。

## 数据与隐私

- 默认数据库为 `backend/data/tipsy_rp.db`，可通过 `TIPSY_DB_PATH` 更改。页面设置明文存放在 `backend/data/runtime_settings.json`。本地存档未加密，界面的加密提示属于虚构剧情。后端无登录验证且允许跨域请求，仅限可信本机使用。
- 云服务会接收相关剧情、角色资料或场景。导入支持 8 MiB 以内的酒馆 V2/V3 PNG 或 JSON。当前后端仅提取 PNG 元数据，原图保存在当前浏览器的 IndexedDB 中。跨设备或清理站点数据后会使用后端头像。
- 前端默认连接 `http://127.0.0.1:8000`。需要修改时，在 `frontend/.env.local` 中设置 `NEXT_PUBLIC_API_BASE_URL`，不含 `/api`，然后重启开发服务或重新构建。

## 验证

```sh
backend/.venv/bin/pytest -v backend/tests/test_backend_mvp.py
cd frontend && npm run lint && npm run build -- --webpack
```
