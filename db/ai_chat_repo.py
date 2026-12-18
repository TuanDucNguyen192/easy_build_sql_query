"""Lưu trữ và quản lý lịch sử cuộc trò chuyện AI Chat Box (Supabase + dự phòng cục bộ)."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import uuid


_SETTINGS_KEY = "ai_chat_sessions_v1"
_LOCAL_FILE = Path("data/local/ai_chat_history.json")
_MAX_SAVED_CHATS = 50


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _is_missing_table_error(exc):
    code = str(getattr(exc, "code", "") or "")
    msg = str(exc).lower()
    return code in ("PGRST205", "42P01") or "does not exist" in msg or "schema cache" in msg


def make_title(messages, max_len=38):
    """Tạo tiêu đề ngắn gọn từ câu hỏi đầu tiên của người dùng."""
    for msg in messages or []:
        if msg.get("role") == "user":
            text = re.sub(r"\s+", " ", str(msg.get("content") or "")).strip()
            if text:
                return text if len(text) <= max_len else text[: max_len - 3].rstrip() + "..."
    return "Cuộc trò chuyện mới"


def _normalize_chat_row(row):
    msgs = row.get("messages_json") if "messages_json" in row else row.get("messages", [])
    if isinstance(msgs, str):
        try:
            msgs = json.loads(msgs)
        except Exception:
            msgs = []
    return {
        "id": row.get("id"),
        "title": row.get("title") or make_title(msgs),
        "messages": msgs if isinstance(msgs, list) else [],
        "created_by": row.get("created_by"),
        "created_at": row.get("created_at") or "",
        "updated_at": row.get("updated_at") or row.get("created_at") or "",
    }


def _read_local():
    if not _LOCAL_FILE.exists():
        return []
    try:
        data = json.loads(_LOCAL_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_local(items):
    _LOCAL_FILE.parent.mkdir(parents=True, exist_ok=True)
    _LOCAL_FILE.write_text(json.dumps(items[:_MAX_SAVED_CHATS], ensure_ascii=False, indent=2), encoding="utf-8")


def _read_app_settings(client):
    res = client.table("app_settings").select("value").eq("key", _SETTINGS_KEY).limit(1).execute()
    if res.data:
        raw = res.data[0].get("value") or "[]"
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    return []


def _write_app_settings(client, items):
    payload = {
        "key": _SETTINGS_KEY,
        "value": json.dumps(items[:_MAX_SAVED_CHATS], ensure_ascii=False),
        "updated_at": _now_iso(),
    }
    client.table("app_settings").upsert(payload, on_conflict="key").execute()


def list_chats(client):
    """Lấy danh sách cuộc trò chuyện đã lưu. Trả về (danh_sách, chế_độ_lưu)."""
    try:
        rows = (
            client.table("ai_chat_history")
            .select("*")
            .order("updated_at", desc=True)
            .order("created_at", desc=True)
            .limit(_MAX_SAVED_CHATS)
            .execute()
            .data
            or []
        )
        return [_normalize_chat_row(r) for r in rows], "supabase"
    except Exception as exc:
        if not _is_missing_table_error(exc):
            pass

    try:
        items = _read_app_settings(client)
        chats = [_normalize_chat_row(r) for r in items]
        chats.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
        return chats, "app_settings"
    except Exception:
        pass

    chats = [_normalize_chat_row(r) for r in _read_local()]
    chats.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
    return chats, "local"


def save_chat(client, chat_id, title, messages, user_id=None):
    """Tạo mới hoặc cập nhật cuộc trò chuyện. Trả về (chat_id, chế_độ_lưu)."""
    clean_msgs = [
        {"role": str(m.get("role", "user")), "content": str(m.get("content", ""))}
        for m in (messages or [])
    ]
    now = _now_iso()
    clean_title = (title or "").strip() or make_title(clean_msgs)

    # 1. Lưu vào bảng riêng ai_chat_history trên Supabase
    try:
        if chat_id is not None and isinstance(chat_id, int):
            res = (
                client.table("ai_chat_history")
                .update({"title": clean_title, "messages_json": clean_msgs, "updated_at": now})
                .eq("id", chat_id)
                .execute()
            )
            if res.data:
                return res.data[0]["id"], "supabase"
        payload = {
            "title": clean_title,
            "messages_json": clean_msgs,
            "updated_at": now,
        }
        if user_id:
            payload["created_by"] = user_id
        res = client.table("ai_chat_history").insert(payload).execute()
        if res.data:
            return res.data[0]["id"], "supabase"
    except Exception:
        pass

    # 2. Dự phòng lưu vào bảng app_settings trên Supabase
    try:
        items = _read_app_settings(client)
        new_id = chat_id or f"s_{uuid.uuid4().hex[:10]}"
        updated = False
        for item in items:
            if item.get("id") == new_id:
                item["title"] = clean_title
                item["messages"] = clean_msgs
                item["updated_at"] = now
                updated = True
                break
        if not updated:
            items.insert(0, {
                "id": new_id,
                "title": clean_title,
                "messages": clean_msgs,
                "created_by": user_id,
                "created_at": now,
                "updated_at": now,
            })
        items.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
        _write_app_settings(client, items)
        return new_id, "app_settings"
    except Exception:
        pass

    # 3. Dự phòng cuối cùng: lưu tệp JSON cục bộ
    items = _read_local()
    new_id = chat_id or f"l_{uuid.uuid4().hex[:10]}"
    updated = False
    for item in items:
        if item.get("id") == new_id:
            item["title"] = clean_title
            item["messages"] = clean_msgs
            item["updated_at"] = now
            updated = True
            break
    if not updated:
        items.insert(0, {
            "id": new_id,
            "title": clean_title,
            "messages": clean_msgs,
            "created_by": user_id,
            "created_at": now,
            "updated_at": now,
        })
    items.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
    _write_local(items)
    return new_id, "local"


def delete_chat(client, chat_id):
    """Xóa một cuộc trò chuyện theo ID."""
    if chat_id is None:
        return
    if isinstance(chat_id, int):
        try:
            client.table("ai_chat_history").delete().eq("id", chat_id).execute()
            return
        except Exception:
            pass

    try:
        items = _read_app_settings(client)
        filtered = [item for item in items if item.get("id") != chat_id]
        if len(filtered) != len(items):
            _write_app_settings(client, filtered)
            return
    except Exception:
        pass

    items = _read_local()
    filtered = [item for item in items if item.get("id") != chat_id]
    if len(filtered) != len(items):
        _write_local(filtered)


def delete_all_chats(client):
    """Xóa toàn bộ lịch sử cuộc trò chuyện."""
    try:
        client.table("ai_chat_history").delete().gte("id", 0).execute()
    except Exception:
        pass
    try:
        _write_app_settings(client, [])
    except Exception:
        pass
    try:
        if _LOCAL_FILE.exists():
            _write_local([])
    except Exception:
        pass
