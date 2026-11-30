from contextvars import ContextVar
import json
import logging
import random
from typing import Any, Optional

vk = None
pending_messages = ContextVar("pending_messages", default=None)
MAIN_KEYBOARD: dict[str, Any] = {
    "one_time": False,
    "inline": False,
    "buttons": [
        [
            {"action": {"type": "text", "label": "Начало"}, "color": "positive"},
            {"action": {"type": "text", "label": "Мой баланс"}, "color": "primary"},
        ],
        [
            {"action": {"type": "text", "label": "Активности"}, "color": "secondary"},
            {"action": {"type": "text", "label": "Мои результаты"}, "color": "secondary"},
        ],
        [
            {"action": {"type": "text", "label": "Прислать результат"}, "color": "secondary"},
            {"action": {"type": "text", "label": "Задать вопрос"}, "color": "secondary"},
        ],
        [
            {"action": {"type": "text", "label": "Сувениры / Аукцион"}, "color": "secondary"},
            {"action": {"type": "text", "label": "Мой профиль"}, "color": "secondary"},
        ],
    ],
}

def get_vk_user_name(user_id: int) -> str:
    try:
        users = vk.users.get(user_ids=user_id)
        if users:
            full_name = f"{users[0].get('first_name', '')} {users[0].get('last_name', '')}".strip()
            if full_name:
                return full_name
    except Exception:
        pass
    return f"Участник #{user_id}"


def send_message(
    peer_id: int,
    text: str,
    keyboard: Optional[dict[str, Any]] = MAIN_KEYBOARD,
    *,
    attachments: Optional[list[str]] = None,
) -> None:
    if not text and not attachments:
        return
    attachments = list(attachments) if attachments else None
    # Запас по длине учитывает эмодзи, которые в VK могут занимать две позиции.
    chunks = []
    while len(text) > 2000:
        end = text.rfind("\n", 0, 2000)
        if end <= 0:
            end = 2000
        chunks.append(text[:end])
        text = text[end:].lstrip("\n")
    for chunk in [*chunks, text]:
        params = {"peer_id": peer_id, "message": chunk, "random_id": random.randint(1, 2**31 - 1)}
        if keyboard is not None:
            params["keyboard"] = json.dumps(keyboard, ensure_ascii=False)
        if attachments:
            batch = attachments[:10]
            attachments = attachments[10:]
            params["attachment"] = ",".join(batch)
        queue = pending_messages.get()
        if queue is None:
            vk.messages.send(**params)
        else:
            queue.append(params)
    while attachments:
        batch = attachments[:10]
        attachments = attachments[10:]
        params = {
            "peer_id": peer_id,
            "message": "Продолжение вложений:",
            "attachment": ",".join(batch),
            "random_id": random.randint(1, 2**31 - 1),
        }
        queue = pending_messages.get()
        if queue is None:
            vk.messages.send(**params)
        else:
            queue.append(params)


def notify_admins(
    text: str,
    *,
    attachments: Optional[list[str]] = None,
    admin_ids: Optional[set[int]] = None,
) -> None:
    if admin_ids is None:
        from .config import ADMIN_IDS
        admin_ids = ADMIN_IDS
    for admin_id in sorted(admin_ids):
        send_message(admin_id, text, keyboard=None, attachments=list(attachments) if attachments else None)


def parse_payload(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


def make_keyboard(rows: list[list[Any]]) -> dict[str, Any]:
    """Строит VK-клавиатуру из строк. Элемент: строка или кортеж (label, color, payload)."""
    buttons = []
    for row in rows:
        btn_row = []
        for item in row:
            if isinstance(item, str):
                label, color, payload = item, "secondary", None
            else:
                label = str(item[0])
                color = item[1] if len(item) > 1 and item[1] else "secondary"
                payload = item[2] if len(item) > 2 else None
            label = label[:40]
            action: dict[str, Any] = {"type": "text", "label": label}
            if payload is not None:
                action["payload"] = json.dumps(payload, ensure_ascii=False)
            btn_row.append({"action": action, "color": color})
        if btn_row:
            buttons.append(btn_row)
    return {"one_time": False, "inline": False, "buttons": buttons[:10]}


def deliver(messages):
    from requests import RequestException
    from vk_api.exceptions import VkApiError

    for params in messages:
        try:
            vk.messages.send(**params)
        except (RequestException, VkApiError) as error:
            logging.warning(
                "Не удалось доставить сообщение ВК в диалог %s (%s: %s)",
                params["peer_id"],
                type(error).__name__,
                error,
            )
