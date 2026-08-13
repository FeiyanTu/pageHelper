"""全局配置：Sciverse Token + OpenAI-compatible LLM + PostgreSQL（fmea 库）+ 可选 MCP。"""
import json
import os

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))  # PageHelper/


class Settings:
    # Sciverse
    SCIVERSE_API_TOKEN: str = os.getenv("SCIVERSE_API_TOKEN", "")
    SCIVERSE_BASE_URL: str = os.getenv("SCIVERSE_BASE_URL", "https://api.sciverse.space")
    # 服务器无法解析 DNS 时：填 Sciverse API 的 IP（如 8.153.109.61），
    # 代码将 IP 直连 + 保留 Host/SNI（等价 curl --resolve api.sciverse.space:443:IP）
    SCIVERSE_API_IP: str = os.getenv("SCIVERSE_API_IP", "")

    # LLM：OpenAI-compatible（Ollama / vLLM / 内网端点）
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "ollama")
    OPENAI_BASE_URL: str = os.getenv("OPENAI_BASE_URL", "http://localhost:11434/v1")
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "")

    # 服务
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = int(os.getenv("PORT", "8020"))

    # PostgreSQL（fmea 库）：会话/消息/用户
    FMEA_DB_URL: str = os.getenv(
        "FMEA_DB_URL",
        "postgresql+psycopg2://postgres:postgres123%21%40%23@10.180.17.11:5433/fmea")

    # 认证：与 fmea-agent 保持一致的 JWT_SECRET
    JWT_SECRET: str = os.getenv(
        "FMEA_JWT_SECRET", "fmea-agent-jwt-secret-key-2026-must-be-at-least-32-bytes")
    JWT_ALGORITHM: str = "HS256"
    TOKEN_EXPIRE_DAYS: int = 7

    # MCP 外部工具（可选）：JSON 数组，每项 {name, command} 或 {name, url, transport}
    # 例: [{"name":"filesystem","command":"npx -y @modelcontextprotocol/server-filesystem D:/tmp"},
    #      {"name":"docs","url":"https://docs.agno.com/mcp","transport":"streamable-http"}]
    MCP_SERVERS_JSON: str = os.getenv("MCP_SERVERS", "")

    @property
    def mcp_servers(self) -> list[dict]:
        """解析 MCP_SERVERS 配置；非法 JSON 或空值返回 []（不抛异常）。"""
        raw = (self.MCP_SERVERS_JSON or "").strip()
        if not raw:
            return []
        try:
            servers = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if not isinstance(servers, list):
            return []
        out = []
        for s in servers:
            if not isinstance(s, dict):
                continue
            item = {"name": str(s.get("name") or "mcp")}
            if s.get("command"):
                item["command"] = str(s["command"])
            if s.get("url"):
                item["url"] = str(s["url"])
                item["transport"] = str(s.get("transport") or "streamable-http")
            if "command" in item or "url" in item:
                out.append(item)
        return out

    @property
    def llm_configured(self) -> bool:
        return bool(self.OPENAI_MODEL) and bool(self.OPENAI_BASE_URL)

    @property
    def sciverse_configured(self) -> bool:
        return bool(self.SCIVERSE_API_TOKEN)


settings = Settings()
