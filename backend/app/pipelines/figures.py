"""流水线 B：图表管线 —— 检索定位论文 → 提取正文图片路径 → resource 下载。

服务 2 个案例：download-figures / multimodal-figure-retrieval
"""
import logging
import re

logger = logging.getLogger(__name__)

# 匹配 markdown 图片 ![alt](path) 与纯相对路径（png/jpg/jpeg/gif/webp/svg）
_IMG_RE = re.compile(r"!\[[^\]]*\]\(([^)]+\.(?:png|jpe?g|gif|webp|svg))\)", re.I)
_PATH_RE = re.compile(r"(?:^|[\s(])([A-Za-z0-9_\-./\\]+\.(?:png|jpe?g|gif|webp|svg))", re.I)


def extract_image_paths(text: str) -> list[str]:
    paths = _IMG_RE.findall(text or "")
    if not paths:
        paths = _PATH_RE.findall(text or "")
    return [p for p in dict.fromkeys(paths) if not p.startswith(("http://", "https://"))]


async def collect_figures(client, query: str, top_k: int = 5,
                          max_figs: int = 10, download: bool = True) -> dict:
    """检索 → 读 top 文档正文 → 提取图片路径 →（可选）下载二进制。"""
    logger.info("[figures] ▶ step1 agentic-search top_k=%s", top_k)
    hits = await client.agentic_search(query, top_k=top_k)
    found, errors = [], []
    for h in hits[:top_k]:
        doc_id = h.get("doc_id")
        if not doc_id:
            continue
        try:
            text = ""
            data = await client.content(doc_id, offset=0, limit=4000)
            text = data.get("text", "")
            paths = extract_image_paths(text)[:max_figs]
            for p in paths:
                item = {"file_name": p, "title": h.get("title", ""),
                        "doc_id": doc_id}
                if download:
                    try:
                        data_bytes = await client.resource(p)
                        item["size"] = len(data_bytes)
                        item["b64"] = _to_b64(data_bytes, p)
                    except Exception as e:
                        item["error"] = str(e)
                        errors.append(p)
                found.append(item)
        except Exception as e:
            logger.warning("[figures] 处理 doc %s 失败: %s", doc_id, e)
    return {"query": query, "figures": found, "errors": errors}


async def collect_paper_figures(client, doc_id: str, max_figs: int = 20,
                                char_limit: int = 200_000) -> list[dict]:
    """读完整篇正文 → 提取全部图片路径 → resource 下载 base64（去重 + 过滤大图）。

    供「读全文」详情的『全部图片』列表使用。
    """
    logger.info("[figures] ▶ collect_paper_figures doc_id=%s limit=%s", doc_id, char_limit)
    text = ""
    offset = 0
    # 循环分段读全文，最多 50 段或字符上限
    for _ in range(50):
        seg = await client.content(doc_id, offset=offset, limit=8000)
        text += seg.get("text", "")
        if len(text) >= char_limit or not seg.get("more"):
            break
        offset = seg.get("next_offset", offset + 8000)
    paths = extract_image_paths(text)
    logger.info("[figures] ▶ 提取到 %s 个图片路径", len(paths))
    figures, seen = [], set()
    for p in paths:
        if p in seen:
            continue
        seen.add(p)
        try:
            data_bytes = await client.resource(p)
            if len(data_bytes) > 2_000_000:  # 过滤 >2MB，避免响应爆炸
                continue
            figures.append({"file_name": p, "b64": _to_b64(data_bytes, p),
                            "size": len(data_bytes)})
            if len(figures) >= max_figs:
                break
        except Exception as e:  # noqa: BLE001 单张失败跳过
            logger.warning("[figures] resource 下载失败 %s: %s", p, e)
    return figures


def _to_b64(data: bytes, path: str) -> str:
    import base64
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else "png"
    mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
            "gif": "image/gif", "webp": "image/webp", "svg": "image/svg+xml"}
    return f"data:{mime.get(ext, 'application/octet-stream')};base64,{base64.b64encode(data).decode()}"
