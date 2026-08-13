"""Mock OpenAI-compatible LLM 端点：验证 PageHelper 全链路（无真实模型时）。

行为（按 messages 中是否已有 tool 结果判定）：
1. 无 tool 结果  → 流式返回 tool_call（search_papers, query=固态电池）
2. 有 tool 结果  → 流式返回引导卡片 JSON（ask_clarification 协议）

用法: python scripts/mock_llm.py  → 监听 9001
然后: OPENAI_BASE_URL=http://127.0.0.1:9001/v1 OPENAI_MODEL=mock uvicorn app.main:app --port 8021
"""
import json
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

app = FastAPI()


def _chunk(delta: dict, finish: str | None) -> str:
    data = {"id": "chatcmpl-" + uuid.uuid4().hex[:8], "object": "chat.completion.chunk",
            "created": int(time.time()), "model": "mock",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


def _text_chunk(content: str) -> str:
    return _chunk({"role": "assistant", "content": content}, None)


@app.post("/v1/chat/completions")
async def completions(req: Request):
    body = await req.json()
    messages = body.get("messages", [])
    has_tool_result = any(m.get("role") == "tool" for m in messages)

    async def gen():
        if not has_tool_result:
            # 第一轮：要求调用 search_papers 工具
            args = json.dumps({"query": "固态电池", "year_from": 2022, "sort_by": "citation_count"},
                              ensure_ascii=False)
            tc = {"id": "call_1", "type": "function",
                  "function": {"name": "search_papers", "arguments": args}}
            yield _chunk({"role": "assistant", "tool_calls": [tc]}, "tool_calls")
        else:
            # 第二轮：输出引导卡片 JSON（ask_clarification 协议）
            card = {"__card__": True,
                    "question": "已检索到固态电池论文，需要我进一步做什么？",
                    "options": ["读第 1 篇全文", "看最高被引的引用关系", "下载相关图表", "调整条件重新检索"],
                    "multi": False}
            yield _text_chunk(json.dumps(card, ensure_ascii=False))
            yield _chunk({}, "stop")
        yield "data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/v1/models")
async def models():
    return {"object": "list", "data": [{"id": "mock", "object": "model"}]}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=9321)
