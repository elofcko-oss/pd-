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
            params["attachment"] = ",".join(attachments)
            attachments = None
        queue = pending_messages.get()
        if queue is None:
            vk.messages.send(**params)
        else:
            queue.append(params)


def deliver(messages):
    from requests import RequestException
    from vk_api.exceptions import VkApiError

    for params in messages:
        try:
            vk.messages.send(**params)
        except (RequestException, VkApiError) as error:
            logging.warning("Не удалось доставить сообщение ВК в диалог %s (%s)",
                            params["peer_id"], type(error).__name__)
