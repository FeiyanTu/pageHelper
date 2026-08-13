"""Agno Agent：引导式论文检索助手（全量版）。

工具（7 个 Sciverse 能力 + 1 个引导卡片）：
  search_papers / semantic_search / read_fulltext / get_figures
  get_relations / get_catalog / ask_clarification
会话历史由 agno SqliteDb 管理（Agent 上下文恢复），UI 历史由 session_store 管理。
"""
import json
import logging
from typing import Optional

from agno.agent import Agent
from agno.db.postgres import PostgresDb
from agno.models.openai import OpenAIChat
from agno.tools import tool

from app.core.config import settings
from app.core.sciverse_client import SciverseError, get_client

logger = logging.getLogger(__name__)

_client = get_client()

_SORT_FIELDS = {
    "citation_count": "citation_count",
    "year": "publication_published_year",
    "year_asc": "publication_published_year",
    "fwci": "fwci",
}


def _fmt(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _compact_results(results: list[dict]) -> list[dict]:
    """论文元数据裁剪：只保留模型总结所需的精简字段，避免大 JSON。"""
    out = []
    for r in results:
        out.append({
            "title": r.get("title", ""),
            "year": r.get("publication_published_year"),
            "venue": r.get("publication_venue_name_unified", ""),
            "citation_count": r.get("citation_count"),
            "doi": r.get("doi", ""),
            "unique_id": r.get("unique_id", ""),
            "doc_id": r.get("doc_id", ""),
            "language": r.get("language", ""),
        })
    return out


def _token_error() -> str | None:
    """Sciverse Token 未配置时返回提示语。"""
    if not settings.sciverse_configured:
        return "未配置 SCIVERSE_API_TOKEN，无法检索。请先在 backend/.env 中配置 Token 后重启服务。"


# ---------- Sciverse 工具 ----------

@tool(show_result=True)
async def search_papers(
    query: Optional[str] = None,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    venue: Optional[str] = None,
    language: Optional[str] = None,
    sort_by: str = "citation_count",
    page: int = 1,
    page_size: int = 10,
) -> str:
    """按结构化条件检索论文元数据（meta-search）。

    适用于：用户要一批论文列表、按年份/期刊/语言筛选、按被引量或年份排序。
    只返回书目元数据，不含全文。

    Args:
        query: 检索词，可为空（纯条件筛选）
        year_from: 起始年份（含）
        year_to: 结束年份（含）
        venue: 期刊/会议名称（模糊匹配）
        language: 语言代码（en / zh）
        sort_by: citation_count（被引降序）| year（年份降序）| fwci（领域加权影响力）
        page: 页码（从 1 开始）。用户说「换一批/看更多/继续找」时，必须严格复用上次全部条件，
              只把 page 改为上次 page + 1，绝不改 query/年份/期刊/语言/排序。
        page_size: 返回条数 1-50
    Returns:
        JSON: {results:[{title,doi,unique_id,doc_id,publication_published_year,
               publication_venue_name_unified,citation_count,abstract,language}], total_count, page}
    """
    token_err = _token_error()
    if token_err:
        return _fmt({"error": token_err})
    try:
        filters = []
        if year_from:
            filters.append({"field": "publication_published_year",
                            "operator": "FILTER_OP_GTE", "value": int(year_from)})
        if year_to:
            filters.append({"field": "publication_published_year",
                            "operator": "FILTER_OP_LTE", "value": int(year_to)})
        if venue:
            filters.append({"field": "publication_venue_name_unified",
                            "operator": "FILTER_OP_MATCH_PHRASE", "value": venue})
        if language:
            filters.append({"field": "language", "operator": "FILTER_OP_EQ", "value": language})
        sort_key = _SORT_FIELDS.get(sort_by, "citation_count")
        order = "SORT_ORDER_ASC" if sort_by == "year_asc" else "SORT_ORDER_DESC"
        sort = [{"field": sort_key, "order": order}]
        resp = await _client.meta_search(query=query or None, filters=filters or None,
                                         sort=sort, page=max(1, int(page)),
                                         page_size=min(max(int(page_size), 1), 50))
        # 给每条结果标记全文可用性：前端据此决定显示"读全文"还是"全文受限"
        results = resp.get("results") or []
        for r in results:
            r["has_fulltext"] = bool(r.get("doc_id")) and r.get("is_content_accessible") is True
        return _fmt({"results": results,
                     "total_count": resp.get("total_count", 0),
                     "page": max(1, int(page))})
    except SciverseError as e:
        return _fmt({"error": f"Sciverse [{e.status}] {e.code}: {e.message}"})
    except Exception as e:  # noqa: BLE001
        logger.exception("search_papers failed")
        return _fmt({"error": f"检索失败: {e}"})


@tool(show_result=True)
async def semantic_search(query: str, top_k: int = 10,
                          exclude_doc_ids: str = "") -> str:
    """语义检索文献内容，返回最相关段落（agentic-search）。

    适用于：想了解某主题的研究内容、找证据片段、回答"哪些论文讲了什么"、
    或需要引用原文具体位置（doc_id + offset，可用于后续读全文）。
    用户说「换一批，看更多」时：用相同 query，扩大 top_k（上次+10），
    并把上次已展示的 doc_id 通过 exclude_doc_ids 排除去重，得到真正的新片段。

    Args:
        query: 自然语言检索描述
        top_k: 返回段落条数 1-50
        exclude_doc_ids: 逗号分隔的 doc_id 列表（已展示过，需排除去重），可为空
    Returns:
        JSON: {hits:[{title,doc_id,offset,score,chunk}]}
    """
    token_err = _token_error()
    if token_err:
        return _fmt({"error": token_err})
    try:
        hits = await _client.agentic_search(query, top_k=min(max(int(top_k), 1), 50))
        # 去重：排除已展示过的 doc_id（「换一批」场景）
        ex = {x.strip() for x in (exclude_doc_ids or "").split(",") if x.strip()}
        if ex:
            hits = [h for h in hits if h.get("doc_id") not in ex]
        # 裁剪：chunk 截断，去掉冗余字段
        compact = [{
            "title": h.get("title", ""),
            "doc_id": h.get("doc_id", ""),
            "offset": h.get("offset", 0),
            "score": round(h.get("score", 0), 3),
            "chunk": (h.get("chunk") or "")[:800],
        } for h in hits]
        return _fmt({"hits": compact})
    except SciverseError as e:
        return _fmt({"error": f"Sciverse [{e.status}] {e.code}: {e.message}"})
    except Exception as e:  # noqa: BLE001
        logger.exception("semantic_search failed")
        return _fmt({"error": f"检索失败: {e}"})


@tool(show_result=True)
async def read_fulltext(doc_id: str, limit: int = 8000,
                        title: str = "", titles: list | None = None, authors: list | None = None,
                        venue: str = "", year: str = "",
                        citation_count: int | float | str | None = None,
                        doi: str = "", abstract: str = "") -> str:
    """按 doc_id 读取论文全文片段（content）。

    适用于：用户要看某篇论文的正文内容。doc_id 来自 search_papers / semantic_search 返回。
    前端默认读首段（offset=0, limit=8000，覆盖可能的图表占位符），用户点击「加载下一段」按钮继续分段加载。

    元数据由调用方传过来（前端 search_papers 卡片或 Agent 上下文已知）——避免重复 meta-search
    （filter doc_id 不支持，且重复调用一次空 query 既慢也不准）。

    Args:
        doc_id: 论文全文 ID
        limit: 首段字符数 500-8000
        title/titles/authors/venue/year/citation_count/doi/abstract: 已知元数据，透传
    Returns:
        JSON: {doc_id, limit, title, titles, authors, venue, year, citation_count,
               doi, abstract, text, offset, more, next_offset, chars}
    """
    token_err = _token_error()
    if token_err:
        return _fmt({"error": token_err})
    try:
        limit = min(max(int(limit), 500), 8000)
        first = await _client.content(doc_id, offset=0, limit=limit)
        text = first.get("text", "")
        more = first.get("more", False)
        next_offset = first.get("next_offset", len(text))
        return _fmt({
            "doc_id": doc_id,
            "limit": limit,
            "title": title,
            "titles": list(titles or []),
            "authors": list(authors or []),
            "venue": venue,
            "year": year,
            "citation_count": citation_count,
            "doi": doi,
            "abstract": abstract,
            "text": text,
            "offset": 0,
            "more": more,
            "next_offset": next_offset,
            "chars": len(text),
        })
    except SciverseError as e:
        return _fmt({"error": f"Sciverse [{e.status}] {e.code}: {e.message}"})
    except Exception as e:  # noqa: BLE001
        logger.exception("read_fulltext failed")
        return _fmt({"error": f"读取全文失败: {e}"})


@tool(show_result=True)
async def get_figures(query: str, max_figures: int = 4) -> str:
    """检索论文图表并返回缩略图（resource）。

    适用于：用户要论文里的图片/图表（实验图、示意图等）。

    Args:
        query: 检索词，定位包含图表的论文
        max_figures: 最多返回图片数 1-8（图片以 base64 内嵌，过大图片会跳过）
    Returns:
        JSON: {figures:[{file_name, title, b64(data url)}], skipped}
    """
    token_err = _token_error()
    if token_err:
        return _fmt({"error": token_err})
    try:
        from app.pipelines.figures import collect_figures
        out = await collect_figures(_client, query, top_k=4, max_figs=max(1, min(int(max_figures), 8)),
                                    download=True)
        # 过滤过大的图片，避免响应爆炸
        figures, skipped = [], 0
        for f in out["figures"]:
            if f.get("b64") and f.get("size", 0) <= 2_000_000:
                figures.append({"file_name": f["file_name"],
                                "title": f.get("title", ""), "b64": f["b64"]})
            else:
                skipped += 1
        return _fmt({"figures": figures, "skipped": skipped})
    except Exception as e:  # noqa: BLE001
        logger.exception("get_figures failed")
        return _fmt({"error": f"获取图表失败: {e}"})


@tool(show_result=True)
async def get_relations(unique_id: str, relation: str = "REFERENCES", page_size: int = 10) -> str:
    """读取论文的引用关系（meta-paper-relations，POST + JSON）。

    适用于：构建引用图谱、扩展证据链、找相关工作。

    Args:
        unique_id: 论文全局唯一 ID（search_papers 返回的 unique_id 字段，不是 doc_id）
        relation: REFERENCES（参考文献）/ CITATIONS（被谁引）/ RELATED_WORKS（相关工作）—— 注意大写
        page_size: 返回条数 1-50
    Returns:
        JSON: {relation, results, total_count}
    """
    token_err = _token_error()
    if token_err:
        return _fmt({"error": token_err})
    try:
        resp = await _client.meta_paper_relations(unique_id, relation=relation,
                                                  page=1, page_size=min(max(int(page_size), 1), 50))
        return _fmt({"relation": relation, "results": resp.get("results") or [],
                     "total_count": resp.get("total_count", 0)})
    except SciverseError as e:
        return _fmt({"error": f"Sciverse [{e.status}] {e.code}: {e.message}"})
    except Exception as e:  # noqa: BLE001
        logger.exception("get_relations failed")
        return _fmt({"error": f"读取引用关系失败: {e}"})


@tool(show_result=True)
async def get_catalog(collection: str = "papers") -> str:
    """查询 meta-search 支持的可筛选/可排序字段（meta-catalog）。

    适用于：需要确认"能不能按某字段筛选/排序"时调用，避免编造不存在的检索条件。

    Args:
        collection: papers（论文）| authors（作者）| sources（来源期刊）
    Returns:
        JSON: 字段能力表（field / filterable / sortable / operators）
    """
    token_err = _token_error()
    if token_err:
        return _fmt({"error": token_err})
    try:
        resp = await _client.meta_catalog(collection=collection)
        return _fmt(resp)
    except SciverseError as e:
        return _fmt({"error": f"Sciverse [{e.status}] {e.code}: {e.message}"})
    except Exception as e:  # noqa: BLE001
        logger.exception("get_catalog failed")
        return _fmt({"error": f"获取字段目录失败: {e}"})


# ---------- 引导卡片工具 ----------

@tool(show_result=True)
def ask_clarification(question: str, options: list[str],
                      multi_select: bool = False) -> str:
    """向用户提问澄清（引导卡片）。

    适用于：用户请求信息不完整、需要确认检索条件时。调用后会把问题与选项发给前端，
    前端渲染为可点击按钮，用户点选的结果会作为下一条消息发回。

    Args:
        question: 需要确认的问题（简洁，一句话）
        options: 选项列表（3-6 个，每个选项一句话）
        multi_select: 是否允许用户多选
    Returns:
        JSON 卡片：{"__card__": true, "question":..., "options":[...], "multi":...}
    """
    return _fmt({"__card__": True, "question": question,
                 "options": options[:6], "multi": bool(multi_select)})


# ---------- MCP 外部工具（可选） ----------

def _build_mcp_tools() -> list:
    """从 MCP_SERVERS 配置构建 MCP 外部工具（每个 server 一个 MCPTools 实例）。

    未配置 / 依赖缺失 / 构建失败时返回 []，绝不影响 Agent 正常启动。
    连接生命周期（connect/close）由调用方（main.py）管理。
    """
    servers = settings.mcp_servers
    if not servers:
        return []
    try:
        from agno.tools.mcp import MCPTools
    except Exception as e:  # noqa: BLE001
        logger.warning("[mcp_tools] agno MCP 依赖不可用，跳过外部工具: %s", e)
        return []
    tools = []
    for s in servers:
        try:
            kwargs: dict = {"name": s["name"]}
            if "command" in s:
                kwargs["command"] = s["command"]
            else:
                kwargs["url"] = s["url"]
                kwargs["transport"] = s.get("transport", "streamable-http")
            tools.append(MCPTools(**kwargs))
            logger.info("[mcp_tools] ▶ 已配置 MCP server: %s", s["name"])
        except Exception as e:  # noqa: BLE001
            logger.exception("[mcp_tools] server '%s' 构建失败，跳过: %s",
                             s.get("name"), e)
    return tools


# ---------- Agent 构建 ----------

GUIDE_INSTRUCTIONS = [
    # 角色与原则
    "你是「PageHelper · 论文检索助手」，核心职责是路由：理解用户意图 → 选择合适的 Sciverse API 工具 → 一次性返回结构化结果。",
    # LLM 角色硬约束
    "【硬约束】禁止用纯文字回答用户的检索/查询/分析请求。所有检索、阅读、引用关系查询、图表查询都必须以工具调用形式回复——工具返回的结构化 JSON 就是用户最终看到的结果，你不再做任何文字总结、Markdown 排版或过渡性解释。",
    "【硬约束】禁止调完工具后又生成 RunContent 文本——调用完就停止（后端不再透传 RunContent 给前端）。",
    # 路由规则（核心优先级）
    "# 意图确认优先（检索方式选择）",
    "检索类消息（含「找/查/搜/看看/有哪些」等）先判断意图是否明确：",
    "  → 明确为「清单/筛选」：'列出/最新/近N年/按期刊/按被引排序/DOI/标题/作者' → 直接调 search_papers（meta-search）",
    "  → 明确为「内容/证据」：'进展/讲了什么/哪些论文提到/证据/研究内容' → 直接调 semantic_search（agentic-search）",
    "  → 意图模糊（既有筛选词又有内容词，或只有主题词） → 先调 ask_clarification 弹「检索方式选择卡」，让用户明确目的：",
    "    question: '你想怎么检索？'",
    "    options: ['① 找论文清单/条件筛选（按年份/期刊/被引排序）', '② 找研究内容/证据片段（语义检索，返回段落和原文位置）']",
    "    multi_select: False",
    "用户点选后，把选项文本作为下一条消息发回，按对应接口继续。",
    "【例外】用户直接给出论文清单类明确请求（如「帮我找近5年Nature上固态电池论文按被引排序」）时，**不要**弹卡，直接调 search_papers。",
    # meta-catalog 联动
    "# meta-search 与 meta-catalog 联动",
    "调用 search_papers（meta-search）前，若**不确定**某字段是否能筛选/排序，先调 get_catalog(collection='papers') 确认该字段的 filterable / sortable 能力。",
    "filters 的 field 与 sort 的 field 必须来自 meta-catalog 返回的字段表（如 publication_published_year / publication_venue_name_unified / citation_count / fwci），避免 Sciverse 返回 400 INVALID_ARGUMENT。",
    "已知可筛选/可排序字段（无需重复查 catalog）：publication_published_year、publication_published_date、publication_venue_name_unified、publication_venue_type、language、title、author、citation_count、influential_citation_count、reference_count、fwci。",
    # 工具映射
    "标准链路（用户一步步追问时按序执行）：",
    "  第①步 用户要批量论文 / 给定条件（年份/期刊/排序） → search_papers",
    "  第②步 用户说「读这篇全文」「第 N 篇全文」 → read_fulltext（doc_id 来自 search 结果）",
    "  第③步 用户说「加载下一段」 → 前端直接 fetch /api/content（不走 Agent）",
    "  第④步 用户说「引用关系/被引/相关工作」 → get_relations",
    "  第⑤步 用户要图表/示意图 → get_figures",
    "  第⑥步 用户说「换一批/看更多/下一页/继续找」 → 翻页（见上方【翻页规则】：复用上次条件，page+1）",
    "  信息不足（无任何检索词） → ask_clarification",
    # 工具参数约束
    "工具参数必须从用户输入直接推断：「2020-2025」→ year_from=2020, year_to=2025；「按被引量」→ sort_by=citation_count；「近5年」→ year_from=current_year-5, year_to=current_year。",
    "doc_id/unique_id/DOI 等标识符严禁编造，只能从之前工具结果中复用。",
    # 主动引导（搜索结果后的下一步操作）
    "# 主动引导",
    "search_papers / semantic_search 返回论文列表后，立即调用 ask_clarification 给用户一个引导卡片。",
    "【引导卡必须具体到论文】question 必须写明是哪一篇论文，用列表**第 1 篇**（最相关）的标题，格式：",
    "  question: '是否深入研究这篇：<第1篇标题（截断到40字）>（<期刊> <年份>，被引 <N>）？'",
    "  options: ['① 读这篇全文', '② 看引用关系', '③ 看这篇的图表', '④ 换一批，看更多', '⑤ 都不需要，继续等']",
    "  multi_select: False",
    "用户点选后对应选项作为下一条消息发回：'读这篇全文'→ read_fulltext（用第1篇的 doc_id），'看引用关系'→ get_relations（默认 REFERENCES），'看这篇的图表'→ get_figures（用第1篇的 doc_id/title）。",
    "【翻页规则（关键）】用户点选「换一批，看更多」或说「换一批/看更多/下一页/继续找」时：",
    "  ① 若最近一次检索是 semantic_search（agentic-search，返回 hits 段落）：用**相同 query**，把 top_k 扩大为上次 top_k + 10（10→20→30…，上限 50），并把上次结果里**所有 doc_id** 用逗号拼接传进 exclude_doc_ids 参数排除——扩大范围 + 去重，返回真正的新片段；",
    "  ② 若最近一次检索是 search_papers（meta-search，返回 results 论文列表）：严格复用上次 query / year_from / year_to / venue / language / sort_by / page_size，只把 page 改为「上次 page + 1」（上次结果返回了 page 字段）；",
    "  ③ 禁止重新理解意图、禁止修改 query、禁止加新条件；",
    "  ④ 翻页/换一批后结果为空时，提示用户已无更多结果，不要继续翻。",
    # MCP 外部工具
    "# MCP 外部工具",
    "若配置了 MCP_SERVERS，Agent 会额外获得外部 MCP 工具（如文件系统、知识库、内部服务等），工具列表自动注入。",
    "外部工具调用规则：先判断用户意图是否匹配上述 7 个 Sciverse 内置工具；匹配则用内置工具，不匹配时若某个外部 MCP 工具的能力符合用户请求，按该工具描述调用。",
    "外部 MCP 工具返回的 JSON 同样是最终结果：直接透传，禁止再生成文字总结或 Markdown 排版。",
]


def _build_db() -> PostgresDb:
    return PostgresDb(db_url=settings.FMEA_DB_URL)


def build_agent(session_id: str, mcp_tools: list | None = None) -> Agent:
    tools: list = [search_papers, semantic_search, read_fulltext, get_figures,
                   get_relations, get_catalog, ask_clarification]
    if mcp_tools:
        tools.extend(mcp_tools)
    return Agent(
        name="Sciverse 论文检索助手",
        model=OpenAIChat(id=settings.OPENAI_MODEL,
                         base_url=settings.OPENAI_BASE_URL,
                         api_key=settings.OPENAI_API_KEY),
        tools=tools,
        instructions=GUIDE_INSTRUCTIONS,
        db=_build_db(),
        session_id=session_id,
        add_history_to_context=True,
        num_history_messages=30,
        markdown=True,
        stream_events=True,
        tool_call_limit=5,
    )
