"""PostgreSQL 连接与表结构（fmea 库，仅新增表，不动其他表）。

- sessions / messages：对话会话与消息（PageHelper 自用，新增表）
- users：复用 fmea 既有表，只做查询与新增，不改结构
"""
import logging
import threading

import psycopg2
import psycopg2.extras
import psycopg2.pool

from app.core.config import settings

logger = logging.getLogger(__name__)

_pool: psycopg2.pool.ThreadedConnectionPool | None = None
_lock = threading.Lock()


def _raw_url() -> str:
    """psycopg2 需要纯 DSN，去掉 SQLAlchemy 前缀。"""
    return settings.FMEA_DB_URL.replace("postgresql+psycopg2://", "postgresql://")


def get_conn():
    """获取连接（连接池）。调用方负责 close() 归还。"""
    global _pool
    with _lock:
        if _pool is None:
            _pool = psycopg2.pool.ThreadedConnectionPool(
                minconn=1, maxconn=10, dsn=_raw_url())
    return _pool.getconn()


def close_conn(conn):
    try:
        _pool.putconn(conn)
    except Exception:
        try:
            conn.close()
        except Exception:
            pass


def execute(sql: str, params: tuple = (), fetch: bool = False, one: bool = False):
    """便捷执行：自动取还连接。"""
    conn = get_conn()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            if fetch:
                rows = cur.fetchone() if one else cur.fetchall()
                return rows
            conn.commit()
            return None
    finally:
        close_conn(conn)


def init_db():
    """建会话/消息表（仅新增，不触碰其他表）。"""
    execute("""
        CREATE TABLE IF NOT EXISTS sessions(
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '新会话',
            created_at DOUBLE PRECISION NOT NULL,
            updated_at DOUBLE PRECISION NOT NULL
        )""")
    execute("""
        CREATE TABLE IF NOT EXISTS messages(
            id BIGSERIAL PRIMARY KEY,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            type TEXT NOT NULL DEFAULT 'text',
            tool_name TEXT NOT NULL DEFAULT '',
            created_at DOUBLE PRECISION NOT NULL
        )""")
    # 兼容老表：补齐新列
    for col, col_def in [("type", "TEXT NOT NULL DEFAULT 'text'"),
                         ("tool_name", "TEXT NOT NULL DEFAULT ''")]:
        execute(f"""
            ALTER TABLE messages ADD COLUMN IF NOT EXISTS {col} {col_def}
        """)
    # 会话归属用户（数据隔离）：老表可能没有 user_id 列，幂等补齐
    execute("""
        ALTER TABLE sessions ADD COLUMN IF NOT EXISTS user_id TEXT NOT NULL DEFAULT ''
    """)
    execute("CREATE INDEX IF NOT EXISTS idx_msg_session ON messages(session_id, id)")
    execute("CREATE INDEX IF NOT EXISTS idx_sess_user ON sessions(user_id, updated_at DESC)")
    logger.info("PostgreSQL 表结构就绪 (fmea 库: sessions/messages, 会话按 user_id 隔离)")
