"""FastAPI 入口：认证 + SSE 对话 + 检索 + 会话管理 + 前端托管。"""
import json
import logging
import os
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import auth, db, session_store
from app.core.config import settings

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(name)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    # 版本标记：重启后从日志第一行可看出是否新代码（必须看到 POST 才是新版）
    logger.info("PageHelper v2.0.0-MCP build | meta_paper_relations=POST | get_relations=REFERENCES")
    logger.info("starting: llm_configured=%s model=%s base=%s",
                settings.llm_configured, settings.OPENAI_MODEL, settings.OPENAI_BASE_URL)
    logger.info("sciverse_token_set=%s", settings.sciverse_configured)
    yield


app = FastAPI(title="PageHelper · 论文检索助手", version="2.0.0", lifespan=lifespan)

app.add_middleware(CORSMiddleware,
                   allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None


class SearchRequest(BaseModel):
    mode: str = "filter"  # "free" | "filter" | "agentic"
    query: str = ""
    year_from: int | None = None
    year_to: int | None = None
    year_preset: str = ""  # near1/near3/near5/near10 → 由后端展开
    venues: list[str] = []
    languages: list[str] = []
    citation_min: int | None = None
    sort_by: str = "relevance"  # relevance/citation_count/year/year_asc/fwci
    page: int = 1
    page_size: int = 20
    # 精准搜索（meta-search 兼容字段）
    title: str = ""
    author: str = ""
    doi: str = ""
    topic: str = ""
    # agentic-search filters 专有字段（严格对齐官方 filters 字段表）
    venue_type: str = ""                              # publication_venue_type
    published_date: str = ""                          # publication_published_date（用户自填 YYYY-MM-DD / YYYY-MM / {gte,lte}）
    influential_citation_min: int | None = None       # influential_citation_count {gte}
    topic_logic: str = "or"                           # topics.logic（and/or）
    topic_domain: str = ""                            # topics.dimensions.primary_topic_domain


class ReadFulltextRequest(BaseModel):
    doc_id: str
    limit: int = 8000
    title: str = ""
    titles: list = []
    authors: list = []
    venue: str = ""
    year: int | float | str | None = None
    # 前端 meta 可能传字符串数字（如 "42"），宽松接收（float/str 都行）
    citation_count: int | float | str | None = None
    doi: str = ""
    abstract: str = ""


def _sse(obj: dict) -> str:
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"


def _summarize_tool(name: str, args_str: str, result_str: str = None) -> str:
    """把工具调用转成中文摘要（含论文标题等关键信息，便于溯源）。"""
    try:
        a = json.loads(args_str) if args_str else {}
    except Exception:  # noqa: BLE001
        a = {}
    r = None
    if result_str:
        try: r = json.loads(result_str)
        except Exception: pass
    line = ""
    if name == "search_papers":
        q = a.get("query") or ""
        yf, yt = a.get("year_from"), a.get("year_to")
        yr = f"（{yf}-{yt}）" if yf and yt else (f"（{yf} 起）" if yf else "")
        sort = {"citation_count": "按被引量", "year": "按年份", "fwci": "按 FWCI",
                "year_asc": "按年份升序"}.get(a.get("sort_by", ""), "")
        line = f"检索论文『{q}』{yr}{(' '+sort) if sort else ''}".strip()
        if r and Array.isArray(r.get("results")):
            titles = [p.get("title", "") for p in r["results"][:5] if p.get("title")]
            if titles:
                line += f"，共 {r.get('total_count', len(titles))} 篇（已看前 {len(titles)}）：" + "、".join(titles[:5])
                if len(titles) < r.get("total_count", 0):
                    line += "…"
    elif name == "semantic_search":
        q = a.get("query", "")
        line = f"语义检索『{q}』"
        if r and Array.isArray(r.get("hits")):
            titles = [h.get("title", "") for h in r["hits"][:5] if h.get("title")]
            if titles:
                line += f"，命中 {len(r['hits'])} 条：" + "、".join(titles)
    elif name == "read_fulltext":
        doc = a.get("doc_id", "")
        line = f"读取全文 doc_id={doc[:16]}{'...' if len(doc) > 16 else ''}"
        if r and r.get("text"):
            preview = (r["text"] or "")[:200].replace("\n", " ")
            title = (r.get("title") or "")
            line += f"，首段 200 字：" + (f"《{title}》" if title else "") + preview
    elif name == "get_figures":
        line = f"获取图表『{a.get('query', '')}』"
        if r and Array.isArray(r.get("figures")):
            files = [f.get("file_name", "") for f in r["figures"][:3] if f.get("file_name")]
            if files:
                line += "，文件：" + "、".join(files)
    elif name == "get_relations":
        uid = a.get("unique_id", "")
        rel = a.get("relation", "")
        line = f"查询引用关系（{rel}）{uid[:16]}{'...' if len(uid) > 16 else ''}"
        if r and Array.isArray(r.get("results")):
            titles = [p.get("title", "") for p in r["results"][:5] if p.get("title")]
            if titles:
                line += f"，{len(r['results'])} 条：" + "、".join(titles)
    elif name == "ask_clarification":
        line = f"确认检索条件『{a.get('question', '')}』"
    elif name == "get_catalog":
        line = "查询字段能力"
    else:
        line = f"调用工具 {name}"
    return line

class Array:
    """Array.isArray 兼容工具（避免 import 重）"""
    @staticmethod
    def isArray(x):
        return isinstance(x, list)


async def _stream_agent(message: str, session_id: str):
    """LLM 只负责路由（选 API + 调工具），结果直达前端，不生成任何文字总结。

    SSE 事件只发出 tool（结构化结果）+ done，不转发 LLM 的 RunContent 文本。
    每次工具调用都完整落库（type=tool_result / card），形成可溯源的聊天记录。

    MCP：每次对话按需 connect 外部 server，用完 close；单个 server 失败则跳过，
    不影响其余工具与 Agent 正常运行。
    """
    from app.agent import _build_mcp_tools, build_agent
    mcp_tools: list = []
    for mt in _build_mcp_tools():
        try:
            await mt.connect()
            mcp_tools.append(mt)
            logger.info("[mcp] ▶ connected %s, functions=%s",
                        getattr(mt, "name", "?"),
                        [getattr(f, "name", "?") for f in getattr(mt, "functions", [])])
        except Exception:  # noqa: BLE001
            logger.exception("[mcp] connect failed, skip: %s", getattr(mt, "name", "?"))
    try:
        agent = build_agent(session_id, mcp_tools=mcp_tools)
        async for event in agent.arun(message, stream=True):
            ev = getattr(event, "event", None)
            ev_name = getattr(ev, "value", str(ev)) if ev is not None else ""
            try:
                    if ev_name == "ToolCallCompleted":
                        t = getattr(event, "tool", None)
                        if t is not None:
                            name = t.tool_name or ""
                            args_str = json.dumps(t.tool_args, ensure_ascii=False) if t.tool_args else ""
                            result_str = t.result or ""
                            # 完整落库：卡片存 result_str（__card__ 在返回值里）、其余存工具结果
                            try:
                                if name == "ask_clarification" and result_str:
                                    session_store.add_message(session_id, "assistant",
                                                              result_str, mtype="card",
                                                              tool_name=name)
                                elif name == "ask_clarification" and args_str:
                                    # 兜底：result 为空时存 args（前端 tryParseCard 也兼容 args）
                                    session_store.add_message(session_id, "assistant",
                                                              args_str, mtype="card",
                                                              tool_name=name)
                                elif result_str:
                                    session_store.add_message(session_id, "assistant",
                                                              result_str, mtype="tool_result",
                                                              tool_name=name)
                            except Exception:  # noqa: BLE001
                                logger.exception("tool message persist failed")
                            yield _sse({"type": "tool",
                                        "name": name,
                                        "args": args_str,
                                        "result": result_str})
                            # ask_clarification 是「等待用户选择」型工具——LLM 调完它后续不应该再
                            # 主动调其他工具（否则用户没选就直接出结果，违背产品意图）。yield 完事件后
                            # 立即发送 done 并 break，让前端 SSE 流结束，agent 不再继续生成。
                            if name == "ask_clarification":
                                yield _sse({"type": "done"})
                                logger.info("[chat] ask_clarification yielded, stop stream for user choice")
                                break
                # RunContent / RunIntermediateContent 不再透传给前端（LLM 不写文字）
            except Exception:  # noqa: BLE001 单个事件失败不中断
                continue
        yield _sse({"type": "done"})
    except Exception as e:  # noqa: BLE001
        logger.exception("chat stream error")
        yield _sse({"type": "error", "message": str(e)})
    finally:
        for mt in mcp_tools:
            try:
                await mt.close()
            except Exception:  # noqa: BLE001 Windows 下 stdio 关闭偶发 cancel-scope 报错，非致命
                logger.warning("[mcp] close failed (non-fatal): %s",
                               getattr(mt, "name", "?"))


@app.post("/api/chat")
async def chat(req: ChatRequest, user: dict = Depends(auth.get_current_user)):
    session_id = req.session_id or session_store.create_session(user["id"])
    # 归属校验：已有 session 必须是当前用户的，否则拒绝（隔离）
    if req.session_id:
        owned = session_store.get_session(req.session_id, user["id"])
        if not owned:
            raise HTTPException(403, "无权访问该会话")
    session_store.add_message(session_id, "user", req.message)
    session_store.set_title(session_id, req.message[:40])

    if not settings.llm_configured:
        async def no_llm():
            yield _sse({"type": "session", "session_id": session_id})
            yield _sse({"type": "error",
                        "message": f"LLM 未配置：请在 .env 设置 OPENAI_MODEL（如 qwen2.5:7b）与 OPENAI_BASE_URL（当前 {settings.OPENAI_BASE_URL}）"})
            yield _sse({"type": "done"})
        return StreamingResponse(no_llm(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    async def gen():
        yield _sse({"type": "session", "session_id": session_id})
        async for chunk in _stream_agent(req.message, session_id):
            yield chunk
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------- 认证 ----------

class LoginRequest(BaseModel):
    email: str
    password: str


class RegisterRequest(BaseModel):
    email: str
    password: str
    display_name: str = ""


@app.post("/api/auth/login")
async def login(req: LoginRequest):
    email = req.email.strip().lower()
    if not email or not req.password:
        raise HTTPException(400, "请填写邮箱和密码")
    user = auth.get_user_by_email(email)
    if not user or not auth.verify_password(req.password, user.get("password_hash", "")):
        raise HTTPException(401, "邮箱或密码错误")
    if not user.get("active", True):
        raise HTTPException(403, "账号已停用")
    token = auth.create_token(user)
    return {"token": token, "user": {
        "id": user["id"], "username": user.get("username", ""),
        "email": user.get("email", ""), "display_name": user.get("display_name", ""),
        "role": user.get("role_code") or user.get("role") or "user"}}


@app.post("/api/auth/register")
async def register(req: RegisterRequest):
    email = req.email.strip().lower()
    if not email or "@" not in email:
        raise HTTPException(400, "请输入有效的邮箱")
    if len(req.password) < 6:
        raise HTTPException(400, "密码至少 6 位")
    try:
        user = auth.register_user(email, req.password, req.display_name.strip())
    except ValueError as e:
        raise HTTPException(409, str(e))
    token = auth.create_token(user)
    return {"token": token, "user": {
        "id": user["id"], "username": user.get("username", ""),
        "email": user.get("email", ""), "display_name": user.get("display_name", ""),
        "role": user.get("role_code") or user.get("role") or "user"}}


@app.get("/api/auth/me")
async def auth_me(user: dict = Depends(auth.get_current_user)):
    return {"user": {
        "id": user["id"], "username": user.get("username", ""),
        "email": user.get("email", ""), "display_name": user.get("display_name", ""),
        "role": user.get("role_code") or user.get("role") or "user"}}


# ---------- 检索（自由 + 条件）----------

def _year_preset_to_range(preset: str) -> tuple[int | None, int | None]:
    import datetime
    now = datetime.date.today().year
    m = {"near1": 1, "near3": 3, "near5": 5, "near10": 10}.get(preset)
    if m is None:
        return None, None
    return now - m, now


@app.post("/api/search")
async def search(req: SearchRequest, user: dict = Depends(auth.get_current_user)):
    if not settings.sciverse_configured:
        raise HTTPException(400, "未配置 SCIVERSE_API_TOKEN，无法检索")
    from app.core.sciverse_client import SciverseError, get_client
    client = get_client()
    try:
        if req.mode == "free":
            hits = await client.agentic_search(req.query or "",
                                              top_k=min(max(req.page_size, 1), 50))
            return {"mode": "free", "hits": hits, "count": len(hits)}

        # 语义检索 + 条件过滤（agentic-search filters，页面字段严格对应官方 filters 字段表）
        if req.mode == "agentic":
            import json as _json
            yp_from, yp_to = _year_preset_to_range(req.year_preset or "")
            year_from = req.year_from if req.year_from is not None else yp_from
            year_to = req.year_to if req.year_to is not None else yp_to
            f: dict = {}
            # lang：取第一个语言代码
            if req.languages:
                f["lang"] = req.languages[0]
            # title：按标题精确匹配
            if req.title.strip():
                f["title"] = req.title.strip()
            # author：作者名（string/string[]，支持多作者）
            if req.author.strip():
                f["author"] = req.author.strip()
            # publication_venue_name_unified：期刊/会议
            if req.venues:
                f["publication_venue_name_unified"] = req.venues[0]
            # publication_venue_type：期刊类型
            if req.venue_type.strip():
                f["publication_venue_type"] = req.venue_type.strip()
            # publication_published_year：范围 {gte, lte}
            yr = {}
            if year_from is not None:
                yr["gte"] = int(year_from)
            if year_to is not None:
                yr["lte"] = int(year_to)
            if yr:
                f["publication_published_year"] = yr
            # publication_published_date：用户直接填字符串（YYYY-MM-DD 或 {gte,lte} 范围对象）
            if req.published_date.strip():
                raw = req.published_date.strip()
                try:
                    f["publication_published_date"] = _json.loads(raw) if raw.startswith(("{", "[")) else raw
                except _json.JSONDecodeError:
                    f["publication_published_date"] = raw
            # citation_count：引用次数下限
            if req.citation_min is not None:
                f["citation_count"] = {"gte": int(req.citation_min)}
            # influential_citation_count：高影响力被引次数下限
            if req.influential_citation_min is not None:
                f["influential_citation_count"] = {"gte": int(req.influential_citation_min)}
            # topics：{logic, dimensions:{primary_topic, primary_topic_domain}}
            if req.topic.strip() or req.topic_domain.strip():
                dims: dict = {}
                if req.topic.strip():
                    dims["primary_topic"] = req.topic.strip()
                if req.topic_domain.strip():
                    dims["primary_topic_domain"] = req.topic_domain.strip()
                f["topics"] = {"logic": req.topic_logic or "or", "dimensions": dims}
            hits = await client.agentic_search(
                req.query or "", top_k=min(max(req.page_size, 1), 50),
                filters=f or None)
            return {"mode": "agentic", "hits": hits, "count": len(hits),
                    "filters": f}

        # 条件筛选：组装 filters
        filters: list[dict] = []
        # 年份：preset 优先
        yp_from, yp_to = _year_preset_to_range(req.year_preset or "")
        year_from = req.year_from if req.year_from is not None else yp_from
        year_to = req.year_to if req.year_to is not None else yp_to
        if year_from is not None:
            filters.append({"field": "publication_published_year",
                            "operator": "FILTER_OP_GTE", "value": int(year_from)})
        if year_to is not None:
            filters.append({"field": "publication_published_year",
                            "operator": "FILTER_OP_LTE", "value": int(year_to)})
        if req.languages:
            filters.append({"field": "language", "operator": "FILTER_OP_IN",
                            "value": req.languages})
        if req.venues:
            filters.append({"field": "publication_venue_name_unified",
                            "operator": "FILTER_OP_IN", "value": req.venues})
        if req.citation_min is not None:
            filters.append({"field": "citation_count",
                            "operator": "FILTER_OP_GTE", "value": int(req.citation_min)})
        if req.title.strip():
            filters.append({"field": "title", "operator": "FILTER_OP_MATCH_PHRASE",
                            "value": req.title.strip()})
        if req.author.strip():
            filters.append({"field": "author.name.keyword",
                            "operator": "FILTER_OP_MATCH_PHRASE", "value": req.author.strip()})
        if req.doi.strip():
            filters.append({"field": "doi", "operator": "FILTER_OP_EQ",
                            "value": req.doi.strip()})
        if req.topic.strip():
            filters.append({"field": "keywords", "operator": "FILTER_OP_MATCH_PHRASE",
                            "value": req.topic.strip()})

        sort = None
        if req.sort_by == "citation_count":
            sort = [{"field": "citation_count", "order": "SORT_ORDER_DESC"}]
        elif req.sort_by == "year":
            sort = [{"field": "publication_published_year", "order": "SORT_ORDER_DESC"}]
        elif req.sort_by == "year_asc":
            sort = [{"field": "publication_published_year", "order": "SORT_ORDER_ASC"}]
        elif req.sort_by == "fwci":
            sort = [{"field": "fwci", "order": "SORT_ORDER_DESC"}]
        # relevance → 不传 sort，由 query 自由模糊匹配
        resp = await client.meta_search(
            query=req.query or None, filters=filters or None, sort=sort,
            page=req.page, page_size=min(max(req.page_size, 1), 50))
        return {"mode": "filter",
                "results": resp.get("results") or [],
                "total_count": resp.get("total_count", 0),
                "page": req.page, "page_size": req.page_size,
                "total_pages": resp.get("total_pages", 1),
                "search_time_ms": resp.get("search_time_ms")}
    except SciverseError as e:
        raise HTTPException(502, f"Sciverse [{e.status}] {e.code}: {e.message}")
    except Exception as e:  # noqa: BLE001
        logger.exception("search failed")
        raise HTTPException(500, f"检索失败: {e}")


# ---------- 会话管理 ----------

@app.get("/api/sessions")
async def sessions_list(limit: int = 50, user: dict = Depends(auth.get_current_user)):
    return {"sessions": session_store.list_sessions(user_id=user["id"], limit=limit)}


@app.post("/api/sessions")
async def sessions_create(user: dict = Depends(auth.get_current_user)):
    sid = session_store.create_session(user["id"])
    return {"session_id": sid}


@app.get("/api/sessions/{sid}")
async def sessions_get(sid: str, user: dict = Depends(auth.get_current_user)):
    s = session_store.get_session(sid, user["id"])
    if not s:
        raise HTTPException(404, "会话不存在")
    return s


@app.delete("/api/sessions/{sid}")
async def sessions_delete(sid: str, user: dict = Depends(auth.get_current_user)):
    session_store.delete_session(sid, user["id"])
    return {"ok": True}


# ---------- 论文全文分段读取（不走 Agent，前端「加载下一段」按钮调用） ----------

@app.get("/api/content")
async def api_content(
    doc_id: str,
    offset: int = 0,
    limit: int = 2048,
    user: dict = Depends(auth.get_current_user),
):
    """分段读取论文全文。前端用 offset/limit 实现"加载下一段"。"""
    if not settings.sciverse_configured:
        raise HTTPException(400, "未配置 SCIVERSE_API_TOKEN")
    from app.core.sciverse_client import SciverseError, get_client
    try:
        lim = min(max(int(limit), 100), 8000)
        off = max(int(offset), 0)
        data = await get_client().content(doc_id, offset=off, limit=lim)
        text = data.get("text", "")
        more = data.get("more", False)
        return {
            "doc_id": doc_id,
            "text": text,
            "offset": off,
            "limit": lim,
            "more": more,
            "next_offset": data.get("next_offset", off + lim) if more else None,
            "chars": len(text),
        }
    except SciverseError as e:
        raise HTTPException(502, f"Sciverse [{e.status}] {e.code}: {e.message}")


@app.post("/api/tool/read_fulltext")
async def api_tool_read_fulltext(req: ReadFulltextRequest, user: dict = Depends(auth.get_current_user)):
    """前端"读全文"按钮调用：返回首段 + 完整元信息（title/中文标题/authors/venue/year/引用/DOI）。"""
    from app.agent import read_fulltext as _read_fulltext_tool
    # 规整类型：year/citation_count 前端可能是字符串数字
    year = str(req.year) if req.year not in (None, "") else ""
    try:
        cites = int(float(req.citation_count)) if req.citation_count not in (None, "", "null") else None
    except (TypeError, ValueError):  # noqa: BLE001
        cites = None
    # agno 2.8 @tool 装饰的 Function 接受位置参数，元数据通过 kwargs 透传
    raw = await _read_fulltext_tool.entrypoint(
        req.doc_id, req.limit,
        title=req.title, titles=req.titles, authors=req.authors,
        venue=req.venue, year=year, citation_count=cites,
        doi=req.doi, abstract=req.abstract,
    )
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        raise HTTPException(500, "工具返回值解析失败")


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "llm_configured": settings.llm_configured,
        "model": settings.OPENAI_MODEL,
        "base_url": settings.OPENAI_BASE_URL,
        "sciverse_token_set": settings.sciverse_configured,
    }


# ---------- 论文全部图片（读全文详情里的「全部图片」列表，不走 Agent） ----------

class PaperFiguresRequest(BaseModel):
    doc_id: str
    max_figs: int = 20


@app.post("/api/paper/figures")
async def api_paper_figures(req: PaperFiguresRequest,
                            user: dict = Depends(auth.get_current_user)):
    """读整篇正文 → 提取全部图片路径 → resource 下载 → base64 列表。"""
    if not settings.sciverse_configured:
        raise HTTPException(400, "未配置 SCIVERSE_API_TOKEN")
    from app.core.sciverse_client import SciverseError, get_client
    from app.pipelines.figures import collect_paper_figures
    try:
        figures = await collect_paper_figures(
            get_client(), req.doc_id,
            max_figs=min(max(req.max_figs, 1), 50))
        return {"doc_id": req.doc_id, "figures": figures, "count": len(figures)}
    except SciverseError as e:
        raise HTTPException(502, f"Sciverse [{e.status}] {e.code}: {e.message}")
    except Exception as e:  # noqa: BLE001
        logger.exception("paper figures failed")
        raise HTTPException(500, f"获取图片失败: {e}")


# ---------- Sciverse resource 代理（前端正文 Markdown 中的图片走这里） ----------

_MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
         "gif": "image/gif", "webp": "image/webp", "svg": "image/svg+xml"}


@app.get("/api/resource")
async def api_resource(file_name: str,
                        user: dict = Depends(auth.get_current_user)):
    """代理 Sciverse resource：前端正文 Markdown 中 <img src="..."> 自动走这里。

    file_name 为相对路径（不含 ../  \\  /开头 等安全约束，依赖 Sciverse 自身校验）。
    返回二进制流 + Content-Type（按扩展名推断）+ Content-Disposition。
    """
    if not settings.sciverse_configured:
        raise HTTPException(400, "未配置 SCIVERSE_API_TOKEN")
    from app.core.sciverse_client import SciverseError, get_client
    try:
        data = await get_client().resource(file_name)
    except SciverseError as e:
        raise HTTPException(502, f"Sciverse [{e.status}] {e.code}: {e.message}")
    except Exception as e:  # noqa: BLE001
        logger.exception("resource proxy failed")
        raise HTTPException(500, f"代理下载失败: {e}")
    ext = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else "png"
    mime = _MIME.get(ext, "application/octet-stream")
    return Response(content=data, media_type=mime,
                    headers={"Content-Disposition": f'inline; filename="{file_name}"'})


# 前端静态托管
_frontend = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "frontend")
if os.path.isdir(_frontend):
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")
