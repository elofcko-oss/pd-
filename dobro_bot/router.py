from typing import Any, Callable

from .admin import handle_admin_command
from .eco import MODULES, handle_eco, keyboard, pause_eco
from .forum import COURSE, course_claimed, proof_attachments
from .storage import save_data, result_history, ensure_user, record_activity_result, set_user_state
from .vk import MAIN_KEYBOARD, deliver, pending_messages, send_message

ABOUT_TEXT = (
    "Привет! Я бот мотивационной программы «ДОБРО.Коины».\n\n"
    "Выполняйте задания и активности программы, копите виртуальную валюту ДОБРО.Коины "
    "и участвуйте в обмене на сувенирную продукцию (в том числе в формате аукциона).\n\n"
    "Что доступно в меню:\n"
    "• Мой баланс — текущий счёт ДОБРО.Коинов;\n"
    "• Активности — список активностей и их стоимость;\n"
    "• Мои результаты — история выполненных активностей;\n"
    "• Прислать результат — отправка подтверждения выполнения (текст, фото, видео);\n"
    "• Задать вопрос — обращение к организаторам;\n"
    "• Сувениры / Аукцион — перечень позиций для розыгрыша/обмена."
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
register_module(example_quiz_module)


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

    if text.casefold() in ("начало", "начать", "/start", "привет"):
        pause_eco(ensure_user(data, from_id))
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

    if handle_admin_command(data, peer_id, from_id, text):
        return

    if any(text == b["action"]["label"] for row in MAIN_KEYBOARD["buttons"] for b in row) and user["state"]:
        pause_eco(user)
        set_user_state(data, from_id, None, draft={})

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
        if name == COURSE and course_claimed(data, from_id):
            send_message(peer_id, "Заявка на курс уже принята или ожидает проверки. Выбери другое задание.")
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
        return

    if user["state"] == "waiting_question":
        question_item = {
            "id": len(data["questions"]) + 1,
            "user_id": from_id,
            "user_name": user["name"],
            "text": text,
        }
        data["questions"].append(question_item)
        set_user_state(data, from_id, None, draft={})
        send_message(peer_id, "Ваш вопрос отправлен организаторам.")
        return

    if text == "Мой баланс":
        send_message(peer_id, f"{user['name']}, ваш баланс: {user['balance']} ДОБРО.Коинов.")

    elif text == "Активности":
        lines = ["Выберите модуль Ростика:"]
        for module in MODULES:
            lines.append(f"• {module.title} — до {module.maximum} коинов")
        if data["activities"]:
            lines.append("Задания организатора (раздел «Прислать результат»):")
            for i, act in enumerate(data["activities"], 1):
                lines.append(f"{i}. {act['name']} — {act['cost']} коинов")
        send_message(peer_id, "\n".join(lines), keyboard([[m.title] for m in MODULES] + [["Меню"]]))

    elif text == "Мои результаты":
        send_message(peer_id, result_history(data, user))

    elif text == "Прислать результат":
        if not data["activities"]:
            send_message(peer_id, "Список активностей пока пуст.")
        else:
            lines = ["Выберите номер выполненной активности:"]
            for i, act in enumerate(data["activities"], 1):
                lines.append(f"{i}. {act['name']} ({act['cost']} коинов)")
            set_user_state(data, from_id, "waiting_submission_activity", draft={"names": [a["name"] for a in data["activities"]]})
            send_message(peer_id, "\n".join(lines))

    elif text == "Задать вопрос":
        set_user_state(data, from_id, "waiting_question", draft={})
        send_message(peer_id, "Напишите ваш вопрос организаторам (или «Отмена»).")

    elif text == "Сувениры / Аукцион":
        if not data["souvenirs"]:
            send_message(peer_id, "Банк сувениров пока не заполнен. Обмен проходит в формате аукциона.")
        else:
            lines = ["Банк сувениров (обмен в формате аукциона):"]
            for i, item in enumerate(data["souvenirs"], 1):
                lines.append(f"{i}. {item['title']} — от {item['cost']} коинов")
            send_message(peer_id, "\n".join(lines))

    else:
        send_message(peer_id, "Используйте кнопки внизу экрана для навигации.")
