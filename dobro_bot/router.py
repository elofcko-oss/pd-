import os
import re
import time
from typing import Any, Callable, Optional

from .admin import handle_admin_command
from .auction import handle_auction, show_souvenirs_and_auction
from .builtins import (
    KIND_LABELS,
    builtin_limit_label,
    builtin_max_coins,
    enabled_builtins,
    handle_builtin,
)
from .config import ADMIN_IDS
from .eco import MODULES, handle_eco, pause_eco
from .forum import (
    activity_limit_label,
    can_submit_activity,
    extract_proof_notes,
    extract_proof_urls,
    proof_attachments,
)
from .home_eco import TITLE as HOME_TITLE, handle_home
from .storage import (
    ensure_user,
    next_id,
    now_iso,
    result_history,
    save_data,
    set_user_identity,
    set_user_state,
    user_admin_ref,
)
from .weekly_habit import TITLE as WEEKLY_TITLE, handle_weekly
from .vk import (
    MAIN_KEYBOARD,
    deliver,
    make_inline_keyboard,
    make_keyboard,
    notify_admins,
    parse_payload,
    pending_messages,
    send_message,
)

ABOUT_TEXT = (
    "Привет! Я бот мотивационной программы «ДОБРО.Коины».\n\n"
    "Выполняйте задания и активности программы, копите виртуальную валюту ДОБРО.Коины "
    "и участвуйте в обмене на сувенирную продукцию в формате аукциона.\n\n"
    "Что доступно в меню:\n"
    "• Мой баланс ДОБРО.Коинов — текущий счёт;\n"
    "• Список активностей — перечень активностей, их стоимость и сувениры;\n"
    "• Мои результаты — история выполненных активностей и заявок;\n"
    "• Фиксация результатов — отправка подтверждения выполнения (текст, фото, видео, документ, репост);\n"
    "• Задать вопрос — обращение к организаторам;\n"
    "• Сувениры / Аукцион — банк сувениров и участие в торгах;\n"
    "• Мой профиль — ваши ФИО / ник для организаторов."
)

_MENTION_RE = re.compile(r"^\[club\d+\|[^\]]+\]\s*[,:\-]?\s*", re.IGNORECASE)

# Антиспам-лимиты для обычных участников (не распространяются на ADMIN_IDS)
BURST_LIMIT = 12
BURST_WINDOW_SEC = 10.0
SUBMISSION_LIMIT = 3
SUBMISSION_WINDOW_SEC = 60.0
QUESTION_COOLDOWN_SEC = 20.0

_burst_hits: dict[int, list[float]] = {}
_burst_warned_until: dict[int, float] = {}
_submission_hits: dict[int, list[float]] = {}
_question_last: dict[int, float] = {}


def reset_rate_limits() -> None:
    _burst_hits.clear()
    _burst_warned_until.clear()
    _submission_hits.clear()
    _question_last.clear()


def _check_burst(uid: int) -> tuple[bool, bool]:
    """Возвращает (allowed, should_warn)."""
    if uid in ADMIN_IDS or BURST_LIMIT <= 0:
        return True, False
    now = time.monotonic()
    hits = [t for t in _burst_hits.get(uid, []) if now - t < BURST_WINDOW_SEC]
    if len(hits) >= BURST_LIMIT:
        _burst_hits[uid] = hits
        warn = now >= _burst_warned_until.get(uid, 0.0)
        if warn:
            _burst_warned_until[uid] = now + BURST_WINDOW_SEC
        return False, warn
    hits.append(now)
    _burst_hits[uid] = hits
    return True, False


def _check_submission_rate(uid: int) -> int:
    """Возвращает 0 если можно отправить заявку, иначе число секунд до снятия ограничения."""
    if uid in ADMIN_IDS or SUBMISSION_LIMIT <= 0:
        return 0
    now = time.monotonic()
    hits = [t for t in _submission_hits.get(uid, []) if now - t < SUBMISSION_WINDOW_SEC]
    _submission_hits[uid] = hits
    if len(hits) >= SUBMISSION_LIMIT:
        return max(1, int(SUBMISSION_WINDOW_SEC - (now - hits[0])) + 1)
    return 0


def _record_submission_hit(uid: int) -> None:
    if uid in ADMIN_IDS or SUBMISSION_LIMIT <= 0:
        return
    now = time.monotonic()
    hits = [t for t in _submission_hits.get(uid, []) if now - t < SUBMISSION_WINDOW_SEC]
    hits.append(now)
    _submission_hits[uid] = hits


def _check_question_cooldown(uid: int) -> int:
    if uid in ADMIN_IDS or QUESTION_COOLDOWN_SEC <= 0:
        return 0
    now = time.monotonic()
    last = _question_last.get(uid)
    if last is not None and now - last < QUESTION_COOLDOWN_SEC:
        return max(1, int(QUESTION_COOLDOWN_SEC - (now - last)) + 1)
    return 0


def _record_question_hit(uid: int) -> None:
    if uid in ADMIN_IDS or QUESTION_COOLDOWN_SEC <= 0:
        return
    _question_last[uid] = time.monotonic()


ModuleHandler = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], bool]
MODULE_HANDLERS: list[ModuleHandler] = []


def register_module(handler: ModuleHandler) -> None:
    MODULE_HANDLERS.append(handler)


register_module(handle_auction)
register_module(handle_home)
register_module(handle_weekly)
register_module(handle_eco)
register_module(handle_builtin)


def _strip_mention(raw_text: str) -> tuple[str, bool]:
    stripped = raw_text.strip()
    match = _MENTION_RE.match(stripped)
    if match:
        return stripped[match.end() :].strip(), True
    return stripped, False


def _activities_text(data: dict[str, Any]) -> str:
    lines = ["Интерактивные модули Ростика:"]
    for module in MODULES:
        lines.append(f"• {module.title} — до {module.maximum} коинов (1 раз за мероприятие)")

    lines.append(f"• {HOME_TITLE} — бытовые советы")

    lines.append(f"• {WEEKLY_TITLE} — одно задание с отчётом за неделю")

    builtins = enabled_builtins(data)
    if builtins:
        lines.append("\nВстроенные активности организатора:")
        for item in builtins:
            label = KIND_LABELS.get(item["kind"], item["kind"])
            reward_str = (
                f"до {builtin_max_coins(item)} коинов"
                if item["kind"] == "quiz"
                else f"{item['reward']} коинов"
            )
            lines.append(f"• [{label}] {item['title']} — {reward_str} ({builtin_limit_label(item)})")

    if data["activities"]:
        lines.append("\nЗадания организатора (раздел «Фиксация результатов»):")
        for i, act in enumerate(data["activities"], 1):
            lines.append(f"{i}. {act['name']} — {act['cost']} коинов ({activity_limit_label(act)})")

    if data["souvenirs"]:
        lines.append("\nБанк сувениров для аукциона:")
        for i, item in enumerate(data["souvenirs"], 1):
            lines.append(f"{i}. {item['title']} — от {item['cost']} коинов")

    return "\n".join(lines)


def _activities_keyboard(data: dict[str, Any]) -> dict[str, Any]:
    buttons: list[Any] = [m.title for m in MODULES]
    buttons.extend([HOME_TITLE, WEEKLY_TITLE])
    for item in enabled_builtins(data):
        buttons.append((item["title"], "primary", {"builtin_start": item["id"]}))
    rows: list[list[Any]] = []
    # Максимум 8 строк под активности, чтобы оставить 2 строки под навигацию (лимит ВК — 10 строк).
    width = 3 if len(buttons) > 16 else 2
    for i in range(0, min(len(buttons), 8 * width), width):
        rows.append(buttons[i : i + width])
    rows.append(["Фиксация результатов", "Сувениры / Аукцион"])
    rows.append(["Меню"])
    return make_keyboard(rows)


def _prompt_identification(data: dict[str, Any], user: dict[str, Any], peer_id: int, prefix: str = "") -> None:
    vk_name = user.get("vk_name") or user["name"]
    set_user_state(data, user["user_id"], "waiting_identification", draft={})
    prompt = (
        f"Идентификация участника: сейчас вы записаны как «{user['name']}».\n"
        "Чтобы организаторы могли точно привязать результаты и сувениры, "
        "подтвердите имя из ВК кнопкой ниже или напишите ваши ФИО / ник:"
    )
    body = f"{prefix}\n\n{prompt}".strip() if prefix else prompt
    kb = make_keyboard([
        [(f"Оставить: {vk_name}", "positive", {"confirm_identity": True})],
        ["Меню"],
    ])
    send_message(peer_id, body, keyboard=kb)


def _handle_group_chat(data: dict[str, Any], msg: dict[str, Any]) -> bool:
    """В групповых беседах бот не спамит и не ломает личные состояния участников."""
    peer_id = msg["peer_id"]
    from_id = msg["from_id"]
    text, mentioned = _strip_mention(msg.get("text", ""))
    payload = parse_payload(msg.get("payload"))
    low = text.casefold()

    if text.startswith("/"):
        if handle_admin_command(data, peer_id, from_id, text, msg=msg):
            return True

    if payload.get("auction_bid") is not None or payload.get("auction_refresh"):
        user = ensure_user(data, from_id)
        return handle_auction(data, user, {**msg, "text": text})

    if low in ("начало", "начать", "/start", "помощь"):
        if mentioned or low in ("/start", "начало"):
            send_message(
                peer_id,
                ABOUT_TEXT + "\n\nДля сдачи заданий, прохождения тестов и вопросов напишите мне в личные сообщения сообщества.",
                keyboard=None,
            )
            return True
        return False

    if low in ("мой баланс", "мой баланс добро.коинов"):
        user = ensure_user(data, from_id)
        send_message(peer_id, f"{user['name']}, ваш баланс: {user['balance']} ДОБРО.Коинов.", keyboard=None)
        return True

    if low in ("активности", "список активностей"):
        send_message(
            peer_id,
            _activities_text(data) + "\n\nЧтобы пройти тест/викторину или прислать результат, напишите мне в ЛС сообщества.",
            keyboard=None,
        )
        return True

    if low in ("сувениры / аукцион", "обновить аукцион"):
        user = ensure_user(data, from_id)
        show_souvenirs_and_auction(data, user, peer_id)
        return True

    if mentioned:
        send_message(
            peer_id,
            "Чтобы сдавать задания, проходить викторины, задавать вопросы и настроить профиль, напишите мне в личные сообщения сообщества.\n"
            "В беседе доступны: «Список активностей», «Мой баланс ДОБРО.Коинов», «Сувениры / Аукцион».",
            keyboard=None,
        )
        return True

    return False


def _message_cursor_key(peer_id: int, group_id: Optional[int] = None) -> str:
    peer = str(peer_id)
    gid = str(group_id).strip() if group_id else os.getenv("VK_GROUP_ID", "").strip()
    return f"{gid}:{peer}" if gid else peer


def handle_message(data: dict, msg: dict, group_id: Optional[int] = None) -> None:
    """Сохраняем результат и ID сообщения одной записью до отправки ответов."""
    uid = msg["from_id"]
    peer_key = _message_cursor_key(msg["peer_id"], group_id)
    mid = msg.get("conversation_message_id") or msg.get("id")
    user = data["users"].get(str(uid), {})
    if mid and mid <= user.get("last_messages", {}).get(peer_key, 0):
        return

    is_dm = msg["peer_id"] == uid
    if is_dm:
        allowed, should_warn = _check_burst(uid)
        if not allowed:
            if should_warn:
                send_message(msg["peer_id"], "Слишком много сообщений подряд. Подождите несколько секунд.", keyboard=None)
            return

    messages: list[dict[str, Any]] = []
    token = pending_messages.set(messages)
    handled = True
    try:
        if not is_dm:
            handled = _handle_group_chat(data, msg)
        else:
            route_message(data, msg)
        if handled and mid and str(uid) in data["users"]:
            data["users"][str(uid)].setdefault("last_messages", {})[peer_key] = mid
    finally:
        pending_messages.reset(token)
    if handled or messages:
        save_data(data)
        deliver(messages)


_MENU_ESCAPE_LABELS = {
    "Начало",
    "Мой баланс",
    "Мой баланс ДОБРО.Коинов",
    "Активности",
    "Список активностей",
    "Мои результаты",
    "Прислать результат",
    "Фиксация результатов",
    "Фиксации результатов",
    "Задать вопрос",
    "Сувениры / Аукцион",
    "Мой профиль",
}


def route_message(data: dict, msg: dict) -> None:
    peer_id = msg["peer_id"]
    from_id = msg["from_id"]
    text = msg.get("text", "").strip()
    attachments = msg.get("attachments", [])
    fwd_messages = msg.get("fwd_messages")
    reply_message = msg.get("reply_message")
    payload = parse_payload(msg.get("payload"))

    if text.casefold() in ("начало", "начать", "/start", "привет"):
        user = ensure_user(data, from_id)
        pause_eco(user)
        if not user.get("identified"):
            _prompt_identification(data, user, peer_id, ABOUT_TEXT)
        else:
            set_user_state(data, from_id, None, draft={})
            send_message(peer_id, ABOUT_TEXT)
        return

    user = ensure_user(data, from_id)

    if text.lower() in ("отмена", "назад", "меню"):
        if text.lower() != "отмена":
            pause_eco(user)
        set_user_state(data, from_id, None, draft={})
        send_message(peer_id, "Выберите раздел в меню.")
        return

    if handle_admin_command(data, peer_id, from_id, text, msg=msg):
        return

    if text in _MENU_ESCAPE_LABELS and user["state"]:
        pause_eco(user)
        set_user_state(data, from_id, None, draft={})

    if payload.get("edit_identity") or text == "Изменить ФИО / ник":
        pause_eco(user)
        _prompt_identification(data, user, peer_id)
        return

    if user["state"] == "waiting_identification":
        vk_name = user.get("vk_name") or user["name"]
        if payload.get("confirm_identity") or text.startswith("Оставить:"):
            set_user_identity(data, from_id, vk_name)
            set_user_state(data, from_id, None, draft={})
            send_message(peer_id, f"Идентификация подтверждена! Вы записаны как «{vk_name}».")
            return
        if len(text) < 2 or len(text) > 80:
            send_message(
                peer_id,
                "Укажите ФИО или ник длиной от 2 до 80 символов, либо нажмите «Меню».",
                keyboard=make_keyboard([
                    [(f"Оставить: {vk_name}", "positive", {"confirm_identity": True})],
                    ["Меню"],
                ]),
            )
            return
        set_user_identity(data, from_id, text)
        set_user_state(data, from_id, None, draft={})
        send_message(peer_id, f"Готово! Организаторы будут видеть вас как «{text}» (VK ID {from_id}).")
        return

    for handler in MODULE_HANDLERS:
        if handler(data, user, msg):
            return

    if user["state"] == "waiting_submission_activity":
        try:
            idx = int(text) - 1
            if idx < 0 or idx >= len(user["draft"].get("names", data["activities"])):
                raise ValueError()
        except ValueError:
            send_message(peer_id, "Введите номер активности из списка или «Отмена».", keyboard=make_keyboard([["Отмена", "Меню"]]))
            return

        names = user["draft"].get("names")
        name = names[idx] if names is not None else data["activities"][idx]["name"]
        activity = next((a for a in data["activities"] if a["name"] == name), None)
        if activity is None:
            set_user_state(data, from_id, None, draft={})
            send_message(peer_id, "Задание снято. Откройте «Фиксация результатов», чтобы обновить список.")
            return
        allowed, reason = can_submit_activity(data, from_id, activity)
        if not allowed:
            set_user_state(data, from_id, None, draft={})
            send_message(peer_id, reason)
            return
        draft = {"activity": name, "cost": activity["cost"]}
        set_user_state(data, from_id, "waiting_submission_proof", draft=draft)
        hint = activity.get("instructions", "Отправь текст или прикрепи фото, видео, документ либо репост.")
        send_message(peer_id, f"«{name}» — {activity['cost']} коинов. {hint}", keyboard=make_keyboard([["Отмена", "Меню"]]))
        return

    if user["state"] == "waiting_submission_proof":
        wait_sec = _check_submission_rate(from_id)
        if wait_sec > 0:
            send_message(
                peer_id,
                f"Вы отправляете заявки слишком часто. Повторите через {wait_sec} сек. (или нажмите «Отмена»).",
                keyboard=make_keyboard([["Отмена", "Меню"]]),
            )
            return
        refs = proof_attachments(attachments, fwd_messages, reply_message)
        extra_notes = extract_proof_notes(attachments, fwd_messages, reply_message)
        urls = extract_proof_urls(attachments, fwd_messages, reply_message)
        comment_parts = [p for p in [text, *extra_notes] if p]
        comment = "\n".join(comment_parts)
        if not refs and not comment:
            send_message(
                peer_id,
                "Пришли текст, ссылку, фото, видео, документ или репост для проверки.",
                keyboard=make_keyboard([["Отмена", "Меню"]]),
            )
            return
        submission = {
            "id": next_id(data["submissions"]),
            "user_id": from_id,
            "user_name": user["name"],
            "activity": user["draft"].get("activity", "Активность"),
            "comment": comment,
            "attachments_count": len(refs),
            "attachments": refs,
            "attachment_urls": urls,
            "source_peer_id": peer_id,
            "source_cmid": msg.get("conversation_message_id"),
            "event": data.get("event_number", 1),
            "cost": user["draft"].get("cost"),
            "status": "на проверке",
            "created_at": now_iso(),
        }
        data["submissions"].append(submission)
        _record_submission_hit(from_id)
        set_user_state(data, from_id, None, draft={})
        sid = submission["id"]
        send_message(peer_id, f"Результат отправлен на проверку! Номер заявки: #{sid}.")
        inline_kb = make_inline_keyboard([
            [(f"Показать #{sid}", "primary", {"admin_cmd": f"/proof {sid}"})],
            [
                (f"Принять #{sid}", "positive", {"admin_cmd": f"/review {sid} принято"}),
                (f"Отклонить #{sid}", "negative", {"admin_reject": sid}),
            ],
        ])
        notify_admins(
            f"Новая заявка #{sid} от {user_admin_ref(from_id, user['name'])}\n"
            f"Время: {submission['created_at']}\n"
            f"Задание: «{submission['activity']}» ({submission['cost']} коинов)\n"
            f"Комментарий: {submission['comment'] or '—'}\n"
            f"Вложений: {submission['attachments_count']}\n\n"
            f"Посмотреть: /proof {sid}\n"
            f"Принять: /review {sid} принято\n"
            f"Отклонить: /review {sid} не_принято <причина>",
            keyboard=inline_kb,
        )
        return

    if user["state"] == "waiting_question":
        wait_sec = _check_question_cooldown(from_id)
        if wait_sec > 0:
            send_message(
                peer_id,
                f"Подождите {wait_sec} сек. перед отправкой следующего вопроса (или нажмите «Отмена»).",
                keyboard=make_keyboard([["Отмена", "Меню"]]),
            )
            return
        refs = proof_attachments(attachments, fwd_messages, reply_message)
        extra_notes = extract_proof_notes(attachments, fwd_messages, reply_message)
        q_text = "\n".join([p for p in [text, *extra_notes] if p])
        if not q_text and not refs:
            send_message(
                peer_id,
                "Напишите текст вопроса (можно прикрепить скриншот) или нажмите «Отмена».",
                keyboard=make_keyboard([["Отмена", "Меню"]]),
            )
            return
        question_item = {
            "id": next_id(data["questions"]),
            "user_id": from_id,
            "user_name": user["name"],
            "text": q_text or "(вопрос с вложением без текста)",
            "attachments": refs,
            "status": "открыт",
            "answer": "",
            "event": data.get("event_number", 1),
            "created_at": now_iso(),
        }
        data["questions"].append(question_item)
        _record_question_hit(from_id)
        set_user_state(data, from_id, None, draft={})
        qid = question_item["id"]
        send_message(peer_id, f"Ваш вопрос #{qid} отправлен организаторам.")
        inline_kb = make_inline_keyboard([
            [(f"Ответить #{qid}", "primary", {"admin_answer": qid})]
        ])
        notify_admins(
            f"Новый вопрос #{qid} ({question_item['created_at']}) от {user_admin_ref(from_id, user['name'])}:\n"
            f"{question_item['text']}\n\nОтветить: /answer {qid} <текст ответа>",
            attachments=refs or None,
            keyboard=inline_kb,
        )
        return

    if text in ("Мой баланс", "Мой баланс ДОБРО.Коинов"):
        send_message(peer_id, f"{user['name']}, ваш баланс: {user['balance']} ДОБРО.Коинов.")

    elif text in ("Активности", "Список активностей"):
        send_message(peer_id, _activities_text(data), keyboard=_activities_keyboard(data))

    elif text == "Мои результаты":
        send_message(peer_id, result_history(data, user))

    elif text in ("Прислать результат", "Фиксация результатов", "Фиксации результатов"):
        if not data["activities"]:
            send_message(peer_id, "Список активностей пока пуст.")
        else:
            lines = ["Выберите номер выполненной активности:"]
            for i, act in enumerate(data["activities"], 1):
                lines.append(f"{i}. {act['name']} ({act['cost']} коинов, {activity_limit_label(act)})")
            set_user_state(data, from_id, "waiting_submission_activity", draft={"names": [a["name"] for a in data["activities"]]})
            send_message(peer_id, "\n".join(lines), keyboard=make_keyboard([["Отмена", "Меню"]]))

    elif text == "Задать вопрос":
        set_user_state(data, from_id, "waiting_question", draft={})
        send_message(peer_id, "Напишите ваш вопрос организаторам (или нажмите «Отмена»).", keyboard=make_keyboard([["Отмена", "Меню"]]))

    elif text == "Сувениры / Аукцион":
        show_souvenirs_and_auction(data, user, peer_id)

    elif text == "Мой профиль":
        status = "подтверждена" if user.get("identified") else "не подтверждена"
        send_message(
            peer_id,
            f"Ваш профиль участника:\n"
            f"• Имя / ФИО: {user['name']}\n"
            f"• Идентификация: {status}\n"
            f"• VK ID: {from_id}\n"
            f"• Баланс: {user['balance']} ДОБРО.Коинов",
            keyboard=make_keyboard([
                [("Изменить ФИО / ник", "primary", {"edit_identity": True})],
                ["Меню"],
            ]),
        )

    else:
        send_message(peer_id, "Используйте кнопки внизу экрана для навигации.")
