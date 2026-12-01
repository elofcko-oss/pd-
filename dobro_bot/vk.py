from contextvars import ContextVar
import json
import logging
from pathlib import Path
import random
import time
from typing import Any, Optional

vk = None
pending_messages = ContextVar("pending_messages", default=None)

# Лимит VK API для токена сообщества — 20 запросов/сек; 0.055 сек даёт безопасный запас.
SEND_DELAY = 0.055
RETRY_BACKOFFS = (0.5, 1.2, 2.5)
RETRYABLE_VK_CODES = {6, 9, 10}  # 6: Too many requests/sec, 9: Flood control, 10: Internal error

MAIN_KEYBOARD: dict[str, Any] = {
    "one_time": False,
    "inline": False,
    "buttons": [
        [
            {"action": {"type": "text", "label": "Начало"}, "color": "positive"},
            {"action": {"type": "text", "label": "Мой баланс ДОБРО.Коинов"}, "color": "primary"},
        ],
        [
            {"action": {"type": "text", "label": "Список активностей"}, "color": "secondary"},
            {"action": {"type": "text", "label": "Мои результаты"}, "color": "secondary"},
        ],
        [
            {"action": {"type": "text", "label": "Фиксация результатов"}, "color": "secondary"},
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
    forward: Optional[dict[str, Any]] = None,
) -> None:
    if not text and not attachments and not forward:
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
    all_chunks = [*chunks, text]
    for idx, chunk in enumerate(all_chunks):
        params: dict[str, Any] = {
            "peer_id": peer_id,
            "message": chunk,
            "random_id": random.randint(1, 2**31 - 1),
        }
        # Клавиатуру вешаем на последний чанк (или на единственный), чтобы она не терялась.
        if keyboard is not None and idx == len(all_chunks) - 1:
            params["keyboard"] = json.dumps(keyboard, ensure_ascii=False)
        if attachments:
            batch = attachments[:10]
            attachments = attachments[10:]
            params["attachment"] = ",".join(batch)
        if forward and idx == 0:
            params["forward"] = json.dumps(forward, ensure_ascii=False)
        queue = pending_messages.get()
        if queue is None:
            _send_with_retry(params)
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
            _send_with_retry(params)
        else:
            queue.append(params)


def notify_admins(
    text: str,
    *,
    attachments: Optional[list[str]] = None,
    keyboard: Optional[dict[str, Any]] = None,
    admin_ids: Optional[set[int]] = None,
) -> None:
    if admin_ids is None:
        from .config import ADMIN_IDS
        admin_ids = ADMIN_IDS
    for admin_id in sorted(admin_ids):
        send_message(
            admin_id,
            text,
            keyboard=keyboard,
            attachments=list(attachments) if attachments else None,
        )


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


def _build_button_rows(rows: list[list[Any]], *, max_rows: int) -> list[list[dict[str, Any]]]:
    buttons: list[list[dict[str, Any]]] = []
    for row in rows:
        btn_row = []
        for item in row:
            if isinstance(item, str):
                label, color, payload = item, "secondary", None
            else:
                label = str(item[0])
                color = item[1] if len(item) > 1 and item[1] else "secondary"
                payload = item[2] if len(item) > 2 else None
            label = " ".join(label.split())[:40] or "Кнопка"
            action: dict[str, Any] = {"type": "text", "label": label}
            if payload is not None:
                action["payload"] = json.dumps(payload, ensure_ascii=False)
            btn_row.append({"action": action, "color": color})
        if btn_row:
            buttons.append(btn_row)
    return buttons[:max_rows]


def make_keyboard(rows: list[list[Any]]) -> dict[str, Any]:
    """Строит нижнюю VK-клавиатуру. Элемент: строка или (label, color, payload)."""
    return {"one_time": False, "inline": False, "buttons": _build_button_rows(rows, max_rows=10)}


def make_inline_keyboard(rows: list[list[Any]]) -> dict[str, Any]:
    """Строит inline-клавиатуру под сообщением (не заменяет нижнюю клавиатуру)."""
    return {"inline": True, "buttons": _build_button_rows(rows, max_rows=6)}


def upload_doc_to_vk(peer_id: int, file_path: Path, title: str) -> Optional[str]:
    """Загружает документ (например CSV-отчёт) в сообщения ВК и возвращает ref вида doc{owner}_{id}."""
    try:
        import requests

        upload_info = vk.docs.getMessagesUploadServer(type="doc", peer_id=peer_id)
        upload_url = upload_info["upload_url"]
        with open(file_path, "rb") as f:
            resp = requests.post(upload_url, files={"file": (title, f)}, timeout=20)
            resp.raise_for_status()
            payload = resp.json()
        if "file" not in payload:
            return None
        saved = vk.docs.save(file=payload["file"], title=title)
        doc = saved.get("doc") if isinstance(saved, dict) else None
        if not doc and isinstance(saved, list) and saved:
            doc = saved[0]
        if doc and "owner_id" in doc and "id" in doc:
            ref = f"doc{doc['owner_id']}_{doc['id']}"
            if doc.get("access_key"):
                ref += "_" + str(doc["access_key"])
            return ref
    except Exception as error:
        logging.warning("Не удалось загрузить файл %s в ВК (%s: %s)", title, type(error).__name__, error)
    return None


def _send_with_retry(params: dict[str, Any]) -> bool:
    from requests import RequestException
    from vk_api.exceptions import VkApiError

    current_params = dict(params)
    attempts = len(RETRY_BACKOFFS) + 1
    for attempt in range(attempts):
        try:
            vk.messages.send(**current_params)
            return True
        except VkApiError as error:
            code = getattr(error, "code", None)
            # Если не удалось приложить forward или чужое вложение, пробуем отправить без них, сохранив текст.
            if "forward" in current_params and code not in RETRYABLE_VK_CODES:
                logging.warning("Отправка с forward в диалог %s не удалась (%s), повтор без forward.", current_params["peer_id"], error)
                current_params.pop("forward", None)
                current_params["random_id"] = random.randint(1, 2**31 - 1)
                continue
            if "attachment" in current_params and current_params.get("message") and code not in RETRYABLE_VK_CODES:
                logging.warning("Отправка с attachment в диалог %s не удалась (%s), повтор без attachment.", current_params["peer_id"], error)
                current_params.pop("attachment", None)
                current_params["message"] += "\n(Часть вложений не удалось прикрепить через VK API — проверьте ссылки выше.)"
                current_params["random_id"] = random.randint(1, 2**31 - 1)
                continue
            if code in RETRYABLE_VK_CODES and attempt < len(RETRY_BACKOFFS):
                delay = RETRY_BACKOFFS[attempt]
                logging.warning(
                    "Лимит/временный сбой VK API (код %s) для диалога %s. Повтор через %.1f сек.",
                    code,
                    current_params["peer_id"],
                    delay,
                )
                time.sleep(delay)
                current_params["random_id"] = random.randint(1, 2**31 - 1)
                continue
            logging.warning(
                "Не удалось доставить сообщение ВК в диалог %s (%s: %s)",
                current_params["peer_id"],
                type(error).__name__,
                error,
            )
            return False
        except RequestException as error:
            if attempt < len(RETRY_BACKOFFS):
                delay = RETRY_BACKOFFS[attempt]
                logging.warning(
                    "Сетевой сбой при отправке в диалог %s (%s). Повтор через %.1f сек.",
                    current_params["peer_id"],
                    type(error).__name__,
                    delay,
                )
                time.sleep(delay)
                continue
            logging.warning(
                "Не удалось доставить сообщение ВК в диалог %s (%s: %s)",
                current_params["peer_id"],
                type(error).__name__,
                error,
            )
            return False
    return False


def deliver(messages: list[dict[str, Any]]) -> tuple[int, int]:
    """Доставляет очередь сообщений с учётом лимита VK API (20 req/sec) и ретраев."""
    delivered = 0
    failed = 0
    throttle = len(messages) > 1 and SEND_DELAY > 0
    for idx, params in enumerate(messages):
        if idx > 0 and throttle:
            time.sleep(SEND_DELAY)
        if _send_with_retry(params):
            delivered += 1
        else:
            failed += 1
    return delivered, failed
