# PageHelper · 论文检索助手

基于 [Sciverse API](https://sciverse.space) 的智能论文检索系统。后端使用 FastAPI + agno（LLM Agent）搭建，前端为原生 HTML/JS 单页应用，通过 SSE 流式输出结构化检索结果。

> LLM 只负责「路由」：理解用户意图 → 选择正确的 Sciverse 接口 → 结果直达前端，全程不生成冗余文字。

## ✨ 功能特性

- **对话式论文检索**：LLM Agent 理解自然语言检索请求，自动选择合适接口（列表筛选 / 语义检索 / 全文阅读）
- **结构化条件检索**（meta-search）：按年份、期刊、语言、被引量、标题、作者、DOI、主题等字段筛选，支持按被引量 / 年份 / FWCI 排序
- **语义检索**（agentic-search）：返回最相关段落 + 原文位置（doc_id + offset），支持「换一批」去重翻页
- **全文分段阅读**：`read_fulltext` / `/api/content` 分段读取论文正文，前端「加载下一段」按钮按需加载
- **引用关系图谱**：查询参考文献（REFERENCES）/ 被引（CITATIONS）/ 相关工作（RELATED_WORKS）
- **论文图表提取**：检索定位论文 → 提取正文图片路径 → 下载为 base64 缩略图
- **引导式澄清**：检索意图不明确时，Agent 弹出可点击选项卡片（ask_clarification）引导用户选择
- **用户认证与会话管理**：邮箱注册 / 登录（JWT），会话按用户隔离，历史记录完整可回溯
- **可选 MCP 外部工具**：通过 `MCP_SERVERS` 配置注入外部能力（文件系统、知识库等）

## 🛠 技术栈

| 层 | 技术 |
| --- | --- |
| 后端 | Python 3.13 · FastAPI · uvicorn |
| Agent 框架 | [agno](https://agno.com)（OpenAI-compatible 模型，支持 Ollama / vLLM / 内网端点） |
| 数据库 | PostgreSQL（fmea 库：用户 / 会话 / 消息；agno SqliteDb 管理 Agent 上下文） |
| 认证 | JWT（HS256，7 天有效） |
| 检索数据源 | Sciverse API（meta-search / agentic-search / content / resource / meta-paper-relations / meta-catalog） |
| 前端 | 原生 HTML + marked + DOMPurify（无构建步骤，FastAPI 静态托管） |

## 📁 目录结构

```
PageHelper/
├── backend/                      # 后端服务
│   ├── app/
│   │   ├── main.py               # FastAPI 入口：认证、SSE 对话、检索、会话管理、前端托管
│   │   ├── agent.py              # agno Agent：7 个 Sciverse 工具 + ask_clarification + 可选 MCP
│   │   ├── auth.py               # 邮箱登录 / 注册、JWT 签发与校验
│   │   ├── db.py                 # PostgreSQL 连接池（sessions / messages 表）
│   │   ├── session_store.py      # 会话与消息存储（按 user_id 隔离）
│   │   ├── pipelines/
│   │   │   └── figures.py        # 图表管线：检索 → 提取图片路径 → resource 下载
│   │   └── core/
│   │       ├── config.py         # 全局配置（读取 .env）
│   │       └── sciverse_client.py# Sciverse 统一 SDK 层（7 个 REST 接口）
│   ├── requirements.txt
│   ├── .env.example              # 配置模板（复制为 .env 后填写）
│   └── .env                      # 本地配置（不入库，含 Token 等敏感信息）
├── frontend/
│   ├── index.html                # 单页前端：登录 + 会话列表 + 聊天 + 结构化结果卡片
│   └── logo.png
├── scripts/
│   └── mock_llm.py               # 本地 LLM 模拟（调试用）
├── install.bat                   # Windows 一键安装依赖（创建 .venv）
├── start.bat                     # Windows 启动（自动杀旧进程 + 打开浏览器）
├── deploy-fast.bat               # Windows 一键部署到远程服务器
├── test-network.sh               # 网络连通性测试
└── update-server.sh              # Linux 服务器端一键更新脚本
```

## 🚀 快速开始

### 环境要求

- Python 3.10+（推荐 3.13）
- PostgreSQL（含 `sessions` / `messages` 表，首次启动自动创建）
- Sciverse API Token（[https://sciverse.space/tokens](https://sciverse.space/tokens) 获取）
- OpenAI-compatible LLM 端点（Ollama / vLLM / 内网服务）

### 安装与启动（Windows）

```bat
:: 1. 安装依赖（首次）
install.bat

:: 2. 配置
copy backend\.env.example backend\.env
:: 编辑 backend\.env：填写 SCIVERSE_API_TOKEN 与 OPENAI_MODEL / OPENAI_BASE_URL

:: 3. 启动（自动打开 http://localhost:8020）
start.bat
```

### 配置说明（backend/.env）

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `SCIVERSE_API_TOKEN` | ✅ | Sciverse 检索 Token，见 <https://sciverse.space/tokens> |
| `OPENAI_MODEL` | ✅ | LLM 模型名（如 `qwen2.5:7b`） |
| `OPENAI_BASE_URL` | ✅ | OpenAI-compatible 端点（默认 `http://localhost:11434/v1`） |
| `OPENAI_API_KEY` | ✅ | 端点密钥（本地 Ollama 填 `ollama` 即可） |
| `FMEA_DB_URL` | ✅ | PostgreSQL 连接串（会话 / 消息 / 用户存储） |
| `SCIVERSE_API_IP` | ❌ | 服务器无法解析 DNS 时填 API IP，走 IP 直连 + 保留 Host/SNI |
| `MCP_SERVERS` | ❌ | 可选 MCP 外部工具，JSON 数组，如 `[{"name":"filesystem","command":"npx -y @modelcontextprotocol/server-filesystem D:/tmp"}]` |

> 未配置 LLM 或 Token 时服务仍可启动，检索接口会返回明确提示，方便先跑通界面。

## 🧠 Agent 工具一览

| 工具 | 用途 |
| --- | --- |
| `search_papers` | 结构化条件检索论文元数据（meta-search），支持翻页 |
| `semantic_search` | 语义检索文献内容段落（agentic-search），支持 exclude 去重 |
| `read_fulltext` | 按 doc_id 读取论文全文片段 |
| `get_figures` | 检索论文图表并返回 base64 缩略图 |
| `get_relations` | 查询引用关系（REFERENCES / CITATIONS / RELATED_WORKS） |
| `get_catalog` | 查询 meta-search 可筛选 / 可排序字段能力表 |
| `ask_clarification` | 向用户提问澄清（前端渲染为可点击选项卡片） |

Agent 路由规则核心：

- 「清单 / 筛选」意图（列出、最新、近 N 年、按期刊、按被引排序）→ `search_papers`
- 「内容 / 证据」意图（进展、讲了什么、证据片段）→ `semantic_search`
- 意图模糊 → `ask_clarification` 弹出「检索方式选择卡」
- 「换一批 / 看更多」→ 严格复用上次检索条件只翻页 / 扩大 top_k 并去重
- `doc_id` / `unique_id` 等标识符严禁编造，只能复用工具结果

## 📡 API 概览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/auth/register` | 邮箱注册 |
| POST | `/api/auth/login` | 登录，返回 JWT |
| GET | `/api/auth/me` | 当前用户信息 |
| POST | `/api/chat` | SSE 对话流（session / tool / done / error 事件） |
| POST | `/api/search` | 直接检索（free / filter / agentic 三种模式） |
| GET | `/api/sessions` | 会话列表（当前用户） |
| GET | `/api/sessions/{sid}` | 会话详情（含消息） |
| DELETE | `/api/sessions/{sid}` | 删除会话 |
| GET | `/api/content` | 论文全文分段读取（offset / limit） |
| POST | `/api/tool/read_fulltext` | 读全文按钮（返回首段 + 完整元信息） |
| POST | `/api/paper/figures` | 论文全部图片列表（base64） |
| GET | `/api/resource` | Sciverse resource 代理（正文图片加载） |
| GET | `/api/health` | 健康检查（含配置状态） |

## 🚢 部署

### Windows 一键部署到 Linux 服务器

```bat
:: 日常更新（只传代码）
deploy-fast.bat

:: 首次部署 / 依赖变更（连同离线 wheels 一起传）
deploy-fast.bat wheels
```

流程：本地打包 → scp 上传 → 服务器执行 `update-server.sh`（停服务 → 备份 → 解压覆盖 → 装依赖 → 启动 → 健康检查）。

### Linux 服务器端手动更新

```bash
cd /data/demo/pageHelper && bash update-server.sh
```

## 📝 备注

- 所有检索结果以结构化 JSON 落库（`messages` 表），聊天记录完整可溯源
- 前端静态文件由 FastAPI 直接托管，无独立构建流程；前端改动后浏览器需 **Ctrl+Shift+R** 强刷
- 服务端口默认 `8020`，可通过 `.env` 的 `PORT` 修改
