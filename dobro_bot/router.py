from typing import Any, Callable

from .admin import handle_admin_command
from .auction import handle_auction, show_souvenirs_and_auction
from .builtins import (
    KIND_LABELS,
    builtin_limit_label,
    builtin_max_coins,
    enabled_builtins,
    handle_builtin,
)
from .eco import MODULES, handle_eco, pause_eco
from .forum import activity_limit_label, can_submit_activity, proof_attachments
from .storage import (
    ensure_user,
    record_activity_result,
    result_history,
    save_data,
    set_user_identity,
    set_user_state,
    user_admin_ref,
)
from .vk import (
    MAIN_KEYBOARD,
    deliver,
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
    "• Мой баланс — текущий счёт ДОБРО.Коинов;\n"
    "• Активности — перечень активностей, их стоимость и сувениры;\n"
    "• Мои результаты — история выполненных активностей и заявок;\n"
    "• Прислать результат — фиксация выполнения задания (текст, фото, видео, документ);\n"
    "• Задать вопрос — обращение к организаторам;\n"
    "• Сувениры / Аукцион — банк сувениров и участие в торгах;\n"
    "• Мой профиль — ваши ФИО / ник для организаторов."
)


ModuleHandler = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], bool]
MODULE_HANDLERS: list[ModuleHandler] = []


def register_module(handler: ModuleHandler) -> None:
    MODULE_HANDLERS.append(handler)


def example_quiz_module(data: dict[str, Any], user: dict[str, Any], msg: dict[str, Any]) -> bool:
    peer_id = msg["peer_id"]
    from_id = msg["from_id"]
    text = msg.get("text", "").strip()

    event = data.get("event_number", 1)
    if text == "Мини-викторина":
        pause_eco(user)
        if any(r["activity"] == text and r.get("event", 1) == event for r in user["completed"]):
            send_message(peer_id, "Мини-викторина уже пройдена на этом мероприятии.")
            return True
        set_user_state(data, from_id, "example_quiz_q1", draft={})
        send_message(
            peer_id,
            "Вопрос: в каком формате проходит обмен на сувениры в программе ДОБРО.Коины?\n"
            "1. Аукцион\n2. Розыгрыш билетов\n\nОтветьте цифрой 1 или 2.",
        )
        return True

    if user.get("state") == "example_quiz_q1":
        set_user_state(data, from_id, None, draft={})
        if text == "1":
            reward = 20
            record_activity_result(data, from_id, "Мини-викторина", coins=reward, event=event)
            send_message(peer_id, f"Верно! Начислено {reward} ДОБРО.Коинов.")
        else:
            send_message(peer_id, "Неверно, попробуйте в следующий раз!")
        return True

    return False


register_module(handle_eco)
register_module(handle_builtin)
register_module(handle_auction)
register_module(example_quiz_module)


def _activities_keyboard(data: dict[str, Any]) -> dict[str, Any]:
    buttons: list[Any] = [m.title for m in MODULES]
    for item in enabled_builtins(data):
        buttons.append((item["title"], "primary", {"builtin_start": item["id"]}))
    rows: list[list[Any]] = []
    # Максимум 8 строк под активности, чтобы оставить 2 строки под навигацию (лимит ВК — 10 строк).
    for i in range(0, min(len(buttons), 16), 2):
        rows.append(buttons[i : i + 2])
    rows.append(["Прислать результат", "Сувениры / Аукцион"])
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


def handle_message(data: dict, msg: dict) -> None:
    """Сохраняем результат и ID сообщения одной записью до отправки ответов."""
    uid = msg["from_id"]
    peer = str(msg["peer_id"])
    mid = msg.get("conversation_message_id") or msg.get("id")
    user = data["users"].get(str(uid), {})
    if mid and mid <= user.get("last_messages", {}).get(peer, 0):
        return
    messages = []
    token = pending_messages.set(messages)
    try:
        route_message(data, msg)
        if mid:
            data["users"][str(uid)].setdefault("last_messages", {})[peer] = mid
    finally:
        pending_messages.reset(token)
    save_data(data)
    deliver(messages)


def route_message(data: dict, msg: dict) -> None:
    peer_id = msg["peer_id"]
    from_id = msg["from_id"]
    text = msg.get("text", "").strip()
    attachments = msg.get("attachments", [])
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

    if any(text == b["action"]["label"] for row in MAIN_KEYBOARD["buttons"] for b in row) and user["state"]:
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
            send_message(peer_id, "Введите номер активности из списка или «Отмена».")
            return

        names = user["draft"].get("names")
        name = names[idx] if names is not None else data["activities"][idx]["name"]
        activity = next((a for a in data["activities"] if a["name"] == name), None)
        if activity is None:
            send_message(peer_id, "Задание снято. Нажми «Прислать результат», чтобы обновить список.")
            return
        allowed, reason = can_submit_activity(data, from_id, activity)
        if not allowed:
            send_message(peer_id, reason)
            return
        draft = {"activity": name, "cost": activity["cost"]}
        set_user_state(data, from_id, "waiting_submission_proof", draft=draft)
        hint = activity.get("instructions", "Отправь текст или прикрепи фото, видео либо документ.")
        send_message(peer_id, f"«{name}» — {activity['cost']} коинов. {hint}")
        return

    if user["state"] == "waiting_submission_proof":
        refs = proof_attachments(attachments)
        if not refs and not text:
            send_message(peer_id, "Пришли текст, фото, видео или документ для проверки.")
            return
        submission = {
            "id": len(data["submissions"]) + 1,
            "user_id": from_id,
            "user_name": user["name"],
            "activity": user["draft"].get("activity", "Активность"),
            "comment": text,
            "attachments_count": len(refs),
            "attachments": refs,
            "event": data.get("event_number", 1),
            "cost": user["draft"].get("cost"),
            "status": "на проверке",
        }
        data["submissions"].append(submission)
        set_user_state(data, from_id, None, draft={})
        send_message(peer_id, f"Результат отправлен на проверку! Номер заявки: #{submission['id']}.")
        notify_admins(
            f"Новая заявка #{submission['id']} от {user_admin_ref(from_id, user['name'])}\n"
            f"Задание: «{submission['activity']}» ({submission['cost']} коинов)\n"
            f"Комментарий: {submission['comment'] or '—'}\n"
            f"Вложений: {submission['attachments_count']}\n\n"
            f"Посмотреть: /proof {submission['id']}\n"
            f"Принять: /review {submission['id']} принято\n"
            f"Отклонить: /review {submission['id']} не_принято <причина>",
        )
        return

    if user["state"] == "waiting_question":
        question_item = {
            "id": len(data["questions"]) + 1,
            "user_id": from_id,
            "user_name": user["name"],
            "text": text,
            "status": "открыт",
            "answer": "",
            "event": data.get("event_number", 1),
        }
        data["questions"].append(question_item)
        set_user_state(data, from_id, None, draft={})
        send_message(peer_id, f"Ваш вопрос #{question_item['id']} отправлен организаторам.")
        notify_admins(
            f"Новый вопрос #{question_item['id']} от {user_admin_ref(from_id, user['name'])}:\n"
            f"{text}\n\nОтветить: /answer {question_item['id']} <текст ответа>",
        )
        return

    if text in ("Мой баланс", "Мой баланс ДОБРО.Коинов"):
        send_message(peer_id, f"{user['name']}, ваш баланс: {user['balance']} ДОБРО.Коинов.")

    elif text in ("Активности", "Список активностей"):
        lines = ["Интерактивные модули Ростика:"]
        for module in MODULES:
            lines.append(f"• {module.title} — до {module.maximum} коинов (1 раз за мероприятие)")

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
            lines.append("\nЗадания организатора (раздел «Прислать результат»):")
            for i, act in enumerate(data["activities"], 1):
                lines.append(f"{i}. {act['name']} — {act['cost']} коинов ({activity_limit_label(act)})")

        if data["souvenirs"]:
            lines.append("\nБанк сувениров для аукциона:")
            for i, item in enumerate(data["souvenirs"], 1):
                lines.append(f"{i}. {item['title']} — от {item['cost']} коинов")

        send_message(peer_id, "\n".join(lines), keyboard=_activities_keyboard(data))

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
            send_message(peer_id, "\n".join(lines))

    elif text == "Задать вопрос":
        set_user_state(data, from_id, "waiting_question", draft={})
        send_message(peer_id, "Напишите ваш вопрос организаторам (или «Отмена»).")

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
