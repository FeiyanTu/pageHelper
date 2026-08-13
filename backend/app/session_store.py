"""会话存储（PostgreSQL fmea 库）：左栏历史 + 消息记录（按 user_id 数据隔离）。"""
import time
import uuid

from app import db


def create_session(user_id: str = "") -> str:
    """新建会话，归属 user_id（数据隔离）。user_id 统一转字符串（users.id 是 integer，sessions.user_id 是 TEXT）。"""
    sid = uuid.uuid4().hex
    now = time.time()
    db.execute("INSERT INTO sessions(id, user_id, created_at, updated_at) VALUES(%s,%s,%s,%s)",
               (sid, str(user_id), now, now))
    return sid


def list_sessions(user_id: str = "", limit: int = 100) -> list[dict]:
    """只返回当前用户自己的会话（user_id 过滤）。

    用户点"新建会话"→ 创建新 session_id → 用户输入与 agent 输出都按序入库。
    切回历史会话可看到完整有序对话。不同用户之间互不可见。
    """
    rows = db.execute("""
        SELECT s.id, s.title, s.updated_at,
               (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id) AS msg_count
        FROM sessions s
        WHERE s.user_id = %s
        ORDER BY s.updated_at DESC LIMIT %s
    """, (str(user_id), limit), fetch=True) or []
    return [dict(r) for r in rows]


def get_session(sid: str, user_id: str = "") -> dict | None:
    """读取会话详情；校验归属，非本人会话返回 None（隔离）。"""
    s = db.execute("SELECT * FROM sessions WHERE id=%s AND user_id=%s",
                   (sid, str(user_id)), fetch=True, one=True)
    if not s:
        return None
    msgs = db.execute(
        "SELECT role, content, type, tool_name, created_at FROM messages "
        "WHERE session_id=%s ORDER BY id",
        (sid,), fetch=True) or []
    return {**dict(s), "messages": [dict(m) for m in msgs]}


def add_message(sid: str, role: str, content: str, mtype: str = "text",
                tool_name: str = ""):
    """按序保存一条消息。type: text / tool_result / card。"""
    now = time.time()
    db.execute(
        "INSERT INTO messages(session_id, role, content, type, tool_name, created_at) "
        "VALUES(%s,%s,%s,%s,%s,%s)",
        (sid, role, content, mtype, tool_name, now))
    db.execute("UPDATE sessions SET updated_at=%s WHERE id=%s", (now, sid))


def set_title(sid: str, title: str):
    title = (title or "").strip().replace("\n", " ")[:40]
    if not title:
        return
    db.execute("UPDATE sessions SET title=%s WHERE id=%s AND title='新会话'",
               (title, sid))


def delete_session(sid: str, user_id: str = ""):
    """删除会话；校验归属，非本人会话不删除（隔离）。"""
    uid = str(user_id)
    db.execute("DELETE FROM messages WHERE session_id=%s AND session_id IN "
               "(SELECT id FROM sessions WHERE id=%s AND user_id=%s)",
               (sid, sid, uid))
    db.execute("DELETE FROM sessions WHERE id=%s AND user_id=%s", (sid, uid))
