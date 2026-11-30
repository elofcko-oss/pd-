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
    if new_file:
        add_catalog(data)
    return data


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
        data["users"][uid] = {
            "user_id": user_id,
            "name": get_vk_user_name(user_id),
            "balance": 0,
            "completed": [],
            "state": None,
            "draft": {},
        }
        save_data(data)
    else:
        user = data["users"][uid]
        user.setdefault("user_id", user_id)
        if "name" not in user:
            user["name"] = get_vk_user_name(user_id)
        user.setdefault("balance", 0)
        user.setdefault("completed", [])
        user.setdefault("state", None)
        user.setdefault("draft", {})
    return data["users"][uid]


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
        user["completed"].append({"activity": reason, "coins": delta, "status": "выполнено"})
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
        lines.append(f"• {event}{item['activity']} ({points}+{item['coins']} коинов, {item.get('status', 'выполнено')})")
    for sub in data["submissions"]:
        if sub["user_id"] == user["user_id"] and sub["status"] != "принято":
            lines.append(f"• Заявка #{sub['id']} «{sub['activity']}» — {sub['status']}")
    return "\n".join(["Результаты участника:", *lines]) if lines else "Результатов пока нет."
