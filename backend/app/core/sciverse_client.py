"""统一 SDK 层：封装 Sciverse 全部 7 个 REST 接口。

所有案例（14 个 cookbook）共用这一层，字段名与 v2 接口严格对齐：
- doc_id 仅在有全文时返回，引用元数据记录本身用 unique_id
- 字段名以 meta-catalog 返回为准，勿硬编码

网络说明：服务器若无法解析 DNS（Temporary failure in name resolution），
通过 SCIVERSE_API_IP 配置 IP 后本层走「IP 直连 + 保留 Host/SNI」，
等价 curl --resolve api.sciverse.space:443:<IP>。
"""
import logging
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

BASE = "https://api.sciverse.space"


class SciverseError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status = status
        self.code = code
        self.message = message
        super().__init__(f"[{status}] {code}: {message}")


class SciverseClient:
    def __init__(self, token: str, base: str = BASE, timeout: float = 60.0,
                 api_ip: str = ""):
        """api_ip 非空时：连接用 IP，但 Host header 与 TLS SNI 保持原域名
        （服务器无 DNS 时必备，等价 curl --resolve）。"""
        self._headers = {"Authorization": f"Bearer {token}"}
        self._timeout = timeout
        p = urlparse(base)
        self._scheme = p.scheme or "https"
        self._host = p.hostname or ""
        self._port = p.port
        self._api_ip = (api_ip or "").strip()
        port = f":{self._port}" if self._port and self._port not in (80, 443) else ""
        if self._api_ip:
            self._base = f"{self._scheme}://{self._api_ip}{port}"
        else:
            self._base = f"{self._scheme}://{self._host}{port}"
        logger.info("[sciverse] base=%s api_ip=%s", self._base, self._api_ip or "(未配置)")

    def _ext(self) -> Optional[dict]:
        """IP 直连时透传 sni_hostname，保证 TLS 证书校验用原域名。"""
        if self._api_ip:
            return {"sni_hostname": self._host}
        return None

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        headers = dict(self._headers)
        if self._api_ip:
            headers["Host"] = self._host  # 显式 Host，服务器按域名路由
        async with httpx.AsyncClient(timeout=self._timeout) as c:
            r = await c.request(method, f"{self._base}{path}",
                                headers=headers, extensions=self._ext(), **kwargs)
        return r

    def _check(self, resp: httpx.Response) -> dict:
        if resp.status_code >= 400:
            try:
                body = resp.json()
                code = body.get("error", {}).get("code") or body.get("code", "UNKNOWN")
                msg = body.get("error", {}).get("message") or body.get("message", resp.text)
            except Exception:
                code, msg = "UNKNOWN", resp.text[:200]
            raise SciverseError(resp.status_code, code, msg)
        return resp.json()

    async def agentic_search(self, query: str, top_k: int = 20,
                             filters: Optional[dict] = None) -> list[dict]:
        """语义检索，返回最相关段落（含 doc_id/offset/score/chunk）。

        filters 为 agentic-search 的条件对象（软过滤，字段间 AND）：
          {"lang": "en", "publication_published_year": {"gte": 2020},
           "publication_venue_name_unified": "Nature",
           "citation_count": {"gte": 100},
           "topics": {"logic": "and", "dimensions": {"primary_topic_domain": "..."}}}
        """
        payload: dict[str, Any] = {"query": query, "top_k": max(1, min(100, top_k))}
        if filters:
            payload["filters"] = filters
        r = await self._request("POST", "/agentic-search", json=payload)
        body = self._check(r)
        return body.get("hits") or []

    async def content(self, doc_id: str, offset: int = 0, limit: int = 2000) -> dict:
        """按 doc_id 分段读取全文。返回 {text, next_offset, more}。"""
        r = await self._request("GET", "/content",
                                params={"doc_id": doc_id, "offset": offset, "limit": limit})
        return self._check(r)

    async def resource(self, file_name: str) -> bytes:
        """按相对路径下载论文图表等二进制附件。"""
        r = await self._request("GET", "/resource", params={"file_name": file_name})
        r.raise_for_status()
        return r.content

    async def meta_catalog(self, collection: str = "papers") -> dict:
        """查询可筛选/可排序字段表。collection: papers / authors / sources。"""
        r = await self._request("GET", "/meta-catalog", params={"collection": collection})
        return self._check(r)

    async def meta_search(
        self,
        query: Optional[str] = None,
        filters: Optional[list[dict]] = None,
        fields: Optional[list[str]] = None,
        sort: Optional[list[dict]] = None,
        page: int = 1,
        page_size: int = 25,
        cursor: Optional[str] = None,
        freshness_boost: Optional[str] = None,
        impact_boost: Optional[str] = None,
    ) -> dict:
        """结构化筛选 + 可选模糊检索。返回 {results, total_count, next_cursor, ...}。"""
        payload: dict[str, Any] = {"page": page, "page_size": page_size}
        if query is not None:
            payload["query"] = query
        if filters:
            payload["filters"] = filters
        if fields:
            payload["fields"] = fields
        if sort:
            payload["sort"] = sort
        if cursor:
            payload["cursor"] = cursor
        if freshness_boost and freshness_boost != "NONE":
            payload["freshness_boost"] = freshness_boost
        if impact_boost and impact_boost != "NONE":
            payload["impact_boost"] = impact_boost
        r = await self._request("POST", "/meta-search", json=payload)
        return self._check(r)

    async def meta_paper_relations(
        self, unique_id: str, relation: str = "REFERENCES",
        page: int = 1, page_size: int = 25,
    ) -> dict:
        """读取引用/被引/相关工作。relation: REFERENCES / CITATIONS / RELATED_WORKS（大写）。

        注意：官方接口为 POST + JSON body，GET 会返回 405。
        """
        r = await self._request(
            "POST", "/meta-paper-relations",
            json={"unique_id": unique_id, "relation": relation,
                  "page": page, "page_size": page_size})
        return self._check(r)


_client: Optional[SciverseClient] = None


def get_client() -> SciverseClient:
    """全局单例。Token 未配置时返回一个会报错的 client，避免 import 期崩溃。"""
    from app.core.config import settings
    global _client
    if _client is None:
        _client = SciverseClient(token=settings.SCIVERSE_API_TOKEN,
                                 base=settings.SCIVERSE_BASE_URL,
                                 api_ip=settings.SCIVERSE_API_IP)
    return _client
