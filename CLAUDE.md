# CLAUDE.md

此文件为 Claude Code (claude.ai/code) 在此仓库中工作时提供指引。


## 规范

- 编写文档时使用中文。

## 开发命令

```bash
cd backend
uv sync                                              # 安装依赖
uv run main.py                                       # 启动开发服务器（默认 :8000）
uv run pytest                                        # 运行全部测试（隔离临时工作区，端口 18000）
uv run pytest tests/test_api_smoke.py -k "test_name" # 运行单个测试
```

```bash
cd frontend
npm install                                            # 安装依赖
npm run dev                                            # 启动开发服务器
```

## 架构

**技术栈**：FastAPI + SQLite + Pydantic，无 ORM、无 LLM SDK。所有 HTTP 和 SQL 均使用标准库（`urllib`、`sqlite3`）。

**分层**（均在 `backend/` 内）：

| 层       | 路径                 | 职责                                                                     |
| -------- | -------------------- | ------------------------------------------------------------------------ |
| 入口     | `main.py`          | FastAPI 应用、CORS、lifespan（DB 初始化）、健康检查端点                  |
| API      | `api/*.py`         | 薄路由层 — 校验输入、委托 services、将异常映射为 HTTP 状态码            |
| Services | `services/*.py`    | 全部业务逻辑 — 小说 I/O、LLM 调用、提取流水线、Skills 引擎              |
| Core     | `core/config.py`   | 基于环境变量的配置（从 `backend/.env` 加载）                           |
| Core     | `core/db.py`       | SQLite 建表 + 连接辅助（`db_session` 上下文管理器）                    |
| Core     | `core/id_types.py` | 公共 ID 编解码 — API 边界使用 `"nov_5"`，services 内部使用 `int(5)` |
| Schemas  | `schemas.py`       | 所有 Pydantic 请求/响应模型（单文件）                                    |

**公共 ID 约定**：数据库主键为 `INTEGER`，但 API 边界使用带前缀的字符串（`nov_5`、`chp_12`、`job_3`、`blk_99`、`mat_abc`、`mdl_1`、`run_7`）。`core/id_types.py` 提供 `make_novel()` / `parse_novel()` / `parse(model_id, expected_prefix="nov")` 等函数进行转换。FastAPI 路径参数使用 `Annotated[str, Path(pattern=r"^nov_\d+$")]` 实现自动 422 校验。

**数据库**：单个 SQLite 文件（`DB_PATH`，默认 `backend/app.db`）。表结构：`model_configs`、`novels`、`novel_chapters`、`extraction_jobs`、`extraction_blocks`、`material_files`、`skill_runs`、`health_check`。外键强制开启。建表语句在 `core/db.py` 中以原始 SQL 字符串声明，启动时通过 `init_db()` 创建。旧版 `model_providers` + `model_configs` 分表结构会在 `_migrate_to_unified_models()` 中自动迁移。

**LLM 客户端**（`services/llm.py`）：支持 3 种协议 — `openai`（chat/completions）、`anthropic`（messages API）、`custom_http`（自定义）。不依赖任何 SDK；直接从 `model_configs` 表行构建 HTTP 请求。未指定 `model_id` 时，`resolve_model()` 自动选用默认 LLM 类型模型。`chat_completion_json()` 封装了 `chat_completion()`，附带轻量级 JSON 修复重试。

**提取流水线**（`services/extraction.py`）：将小说转化为结构化 markdown 素材的 ETL 流程：

1. 在章节边界处切分文本（`services/chunking.py`，目标每块 50k 字符，800 字符重叠）
2. 逐块 LLM 提取（角色卡、世界观、情节点等）
3. 跨块聚合（合并角色档案、生成节拍表、伏笔索引）
4. 渲染为 11 个 markdown 文件，输出到 `data/materials/{novel_id}/{job_id}/`
5. 在 `material_files` 表中登记文件

状态机：`pending → chunking → extracting → aggregating → writing → done`（任意阶段可 → `failed`）。

**Skills 引擎**（`services/skills.py`）：以 `SkillSpec` 数据类定义 6 个创作场景技能。每个技能列出 `required_files`（需加载的素材路径）、输入项（渲染为表单）以及包含 `{{knowledge:rel_path}}` 占位符的提示词模板，占位符会被替换为实际加载的素材内容。支持多小说融合。

## 测试

测试位于 `backend/tests/`。`conftest.py` 将 `DB_PATH` / `NOVEL_STORAGE_DIR` / `MATERIAL_STORAGE_DIR` 设置为临时 `data/test_run/` 目录，并在 18000 端口以子进程方式启动 uvicorn。测试通过 `urllib` 发送真实 HTTP 请求。不 mock 数据库 — 后端每次 session 使用干净的 SQLite 文件。
