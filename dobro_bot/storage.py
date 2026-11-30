import json
import os
import tempfile
from pathlib import Path
from typing import Any, Optional

from .config import DATA_FILE
from .forum import add_catalog
from .vk import get_vk_user_name, pending_messages


def load_data() -> dict[str, Any]:
    new_file = not Path(DATA_FILE).exists()
    if not new_file:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = {}

    data.setdefault("users", {})
    data.setdefault("activities", [])
    data.setdefault("souvenirs", [])
    data.setdefault("submissions", [])
    data.setdefault("questions", [])
    data.setdefault("builtin_activities", [])
    data.setdefault("auction", None)
    data.setdefault("auction_history", [])
    if "next_builtin_id" not in data:
        max_bid = max((b.get("id", 0) for b in data["builtin_activities"]), default=0)
        data["next_builtin_id"] = max_bid + 1
    if "next_lot_id" not in data:
        max_lid = max((h.get("id", 0) for h in data["auction_history"]), default=0)
        if data["auction"]:
            max_lid = max(max_lid, data["auction"].get("id", 0))
        data["next_lot_id"] = max_lid + 1
    if new_file:
        add_catalog(data)
        save_data(data)
    return data


def next_id(items: list[dict[str, Any]]) -> int:
    return max((int(item.get("id", 0)) for item in items), default=0) + 1


def save_data(data: dict[str, Any]) -> None:
    if pending_messages.get() is not None:
        return  # Входящее сообщение фиксируется целиком перед отправкой ответов.
    path = Path(DATA_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
        try:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def ensure_user(data: dict[str, Any], user_id: int) -> dict[str, Any]:
    uid = str(user_id)
    if uid not in data["users"]:
        vk_name = get_vk_user_name(user_id)
        data["users"][uid] = {
            "user_id": user_id,
            "name": vk_name,
            "vk_name": vk_name,
            "identified": False,
            "balance": 0,
            "completed": [],
            "state": None,
            "draft": {},
        }
        save_data(data)
    else:
        user = data["users"][uid]
        user.setdefault("user_id", user_id)
        fallback_name = f"Участник #{user_id}"
        if "name" not in user:
            fetched = get_vk_user_name(user_id)
            user["name"] = fetched
            user["vk_name"] = fetched
        elif not user.get("identified") and user["name"] == fallback_name:
            fetched = get_vk_user_name(user_id)
            if fetched != fallback_name:
                user["name"] = fetched
                user["vk_name"] = fetched
                save_data(data)
        user.setdefault("vk_name", user["name"])
        user.setdefault("identified", False)
        user.setdefault("balance", 0)
        user.setdefault("completed", [])
        user.setdefault("state", None)
        user.setdefault("draft", {})
    return data["users"][uid]


def user_admin_ref(user_id: int, name: str) -> str:
    return f"{name} (ID {user_id}, https://vk.com/id{user_id})"


def set_user_identity(data: dict[str, Any], user_id: int, display_name: str) -> dict[str, Any]:
    user = ensure_user(data, user_id)
    user["name"] = display_name.strip()
    user["identified"] = True
    save_data(data)
    return user


def set_user_state(
    data: dict[str, Any],
    user_id: int,
    state: Optional[str],
    draft: Optional[dict[str, Any]] = None,
) -> None:
    user = ensure_user(data, user_id)
    user["state"] = state
    if draft is not None:
        user["draft"] = draft
    save_data(data)


def change_coins(
    data: dict[str, Any],
    user_id: int,
    delta: int,
    reason: str = "",
    record_completed: bool = False,
    allow_negative: bool = False,
) -> tuple[bool, int]:
    user = ensure_user(data, user_id)
    new_balance = user["balance"] + delta
    if not allow_negative and new_balance < 0:
        return False, user["balance"]

    user["balance"] = new_balance
    if record_completed and reason:
        status = "начислено организатором" if delta >= 0 else "списано организатором"
        user["completed"].append({
            "activity": reason,
            "coins": delta,
            "status": status,
            "event": data.get("event_number", 1),
        })
    save_data(data)
    return True, user["balance"]


def record_activity_result(
    data: dict[str, Any],
    user_id: int,
    activity_name: str,
    coins: int = 0,
    status: str = "выполнено",
    event: Optional[int] = None,
) -> None:
    user = ensure_user(data, user_id)
    user["completed"].append(
        {
            "activity": activity_name,
            "coins": coins,
            "status": status,
            "event": event if event is not None else data.get("event_number", 1),
        }
    )
    if coins > 0 and status in ("выполнено", "принято"):
        user["balance"] += coins
    save_data(data)


def result_history(data, user):
    lines = []
    for item in user.get("completed", []):
        event = f"Мероприятие {item['event']} · " if item.get("event") else ""
        points = f"{item['coins']} из {item['maximum']} баллов, " if "maximum" in item else ""
        coins_val = item["coins"]
        coins_str = f"+{coins_val}" if coins_val >= 0 else str(coins_val)
        lines.append(f"• {event}{item['activity']} ({points}{coins_str} коинов, {item.get('status', 'выполнено')})")
    for sub in data["submissions"]:
        if sub["user_id"] == user["user_id"] and sub["status"] != "принято":
            note = f" — комментарий: {sub['review_comment']}" if sub.get("review_comment") else ""
            lines.append(f"• Заявка #{sub['id']} «{sub['activity']}» — {sub['status']}{note}")
    return "\n".join(["Результаты участника:", *lines]) if lines else "Результатов пока нет."
