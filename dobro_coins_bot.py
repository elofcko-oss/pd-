import json
import os
import random
from typing import Any, Callable, Optional

import vk_api
from vk_api.bot_longpoll import VkBotEventType, VkBotLongPoll

TOKEN = os.getenv("VK_TOKEN", "ВАШ_ТОКЕН_VK")
GROUP_ID = 240098258
ADMIN_IDS: set[int] = set()

DATA_FILE = "data.json"

vk_session = vk_api.VkApi(token=TOKEN)
longpoll = VkBotLongPoll(vk_session, group_id=GROUP_ID)
vk = vk_session.get_api()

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


def load_data() -> dict[str, Any]:
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = {}

    data.setdefault("users", {})
    data.setdefault("activities", [])
    data.setdefault("souvenirs", [])
    data.setdefault("submissions", [])
    data.setdefault("questions", [])
    return data


def save_data(data: dict[str, Any]) -> None:
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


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
        user.setdefault("name", get_vk_user_name(user_id))
        user.setdefault("balance", 0)
        user.setdefault("completed", [])
        user.setdefault("state", None)
        user.setdefault("draft", {})
    return data["users"][uid]


def send_message(
    peer_id: int,
    text: str,
    keyboard: Optional[dict[str, Any]] = MAIN_KEYBOARD,
) -> None:
    params: dict[str, Any] = {
        "peer_id": peer_id,
        "message": text,
        "random_id": random.randint(1, 2**31 - 1),
    }
    if keyboard is not None:
        params["keyboard"] = json.dumps(keyboard, ensure_ascii=False)
    vk.messages.send(**params)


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
) -> None:
    user = ensure_user(data, user_id)
    user["completed"].append(
        {
            "activity": activity_name,
            "coins": coins,
            "status": status,
        }
    )
    if coins > 0 and status in ("выполнено", "принято"):
        user["balance"] += coins
    save_data(data)


ModuleHandler = Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], bool]
MODULE_HANDLERS: list[ModuleHandler] = []


def register_module(handler: ModuleHandler) -> None:
    MODULE_HANDLERS.append(handler)


def example_quiz_module(data: dict[str, Any], user: dict[str, Any], msg: dict[str, Any]) -> bool:
    peer_id = msg["peer_id"]
    from_id = msg["from_id"]
    text = msg.get("text", "").strip()

    if text == "Мини-викторина":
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
            record_activity_result(data, from_id, "Мини-викторина", coins=reward, status="выполнено")
            send_message(peer_id, f"Верно! Начислено {reward} ДОБРО.Коинов.")
        else:
            send_message(peer_id, "Неверно, попробуйте в следующий раз!")
        return True

    return False


register_module(example_quiz_module)


def handle_admin_command(data: dict[str, Any], peer_id: int, from_id: int, text: str) -> bool:
    if from_id not in ADMIN_IDS or not text.startswith("/"):
        return False

    parts = text.split()
    cmd = parts[0].lower()

    if cmd == "/help":
        send_message(
            peer_id,
            "Команды организатора:\n"
            "/add_act <баллы> <название> — добавить активность\n"
            "/del_act <номер> — удалить активность\n"
            "/add_souvenir <баллы> <название> — добавить сувенир\n"
            "/coins <+баллы|-баллы> <vk_id> <причина> — начислить/списать коины\n"
            "/submissions — список заявок на проверке\n"
            "/review <id_заявки> <принято|не_принято> — модерация заявки\n"
            "/questions — вопросы участников\n"
            "/reset_coins — обнулить балансы после мероприятия",
        )
        return True

    if cmd == "/add_act" and len(parts) >= 3:
        try:
            cost = int(parts[1])
            name = " ".join(parts[2:]).strip()
            if not name:
                raise ValueError()
            data["activities"].append({"name": name, "cost": cost})
            save_data(data)
            send_message(peer_id, f"Добавлена активность: «{name}» — {cost} коинов.")
        except ValueError:
            send_message(peer_id, "Формат: /add_act 50 Название активности")
        return True

    if cmd == "/del_act" and len(parts) == 2:
        try:
            idx = int(parts[1]) - 1
            if idx < 0 or idx >= len(data["activities"]):
                raise ValueError()
            removed = data["activities"].pop(idx)
            save_data(data)
            send_message(peer_id, f"Удалена активность: «{removed['name']}».")
        except ValueError:
            send_message(peer_id, "Формат: /del_act <номер_из_списка>")
        return True

    if cmd == "/add_souvenir" and len(parts) >= 3:
        try:
            cost = int(parts[1])
            title = " ".join(parts[2:]).strip()
            if not title:
                raise ValueError()
            data["souvenirs"].append({"title": title, "cost": cost})
            save_data(data)
            send_message(peer_id, f"Добавлен сувенир: «{title}» — {cost} коинов.")
        except ValueError:
            send_message(peer_id, "Формат: /add_souvenir 150 Футболка")
        return True

    if cmd == "/coins" and len(parts) >= 3:
        try:
            delta = int(parts[1])
            target_id = int(parts[2])
            reason = " ".join(parts[3:]).strip() or "Корректировка организатором"
            ok, new_bal = change_coins(
                data,
                target_id,
                delta,
                reason=reason,
                record_completed=(delta > 0),
                allow_negative=True,
            )
            if ok:
                send_message(peer_id, f"Баланс участника {target_id}: {new_bal} коинов.")
                send_message(
                    target_id,
                    f"Изменение баланса ({delta:+d} ДОБРО.Коинов). Причина: {reason}. Текущий баланс: {new_bal}.",
                )
        except ValueError:
            send_message(peer_id, "Формат: /coins +50 123456789 Причина")
        return True

    if cmd == "/submissions":
        pending = [s for s in data["submissions"] if s["status"] == "на проверке"]
        if not pending:
            send_message(peer_id, "Заявок на проверке нет.")
        else:
            lines = ["Заявки на проверке:"]
            for s in pending:
                lines.append(
                    f"#{s['id']} | {s['user_name']} (ID {s['user_id']}) | "
                    f"«{s['activity']}» | вложений: {s['attachments_count']} | "
                    f"комментарий: {s['comment'] or '—'}"
                )
            send_message(peer_id, "\n".join(lines))
        return True

    if cmd == "/review" and len(parts) == 3:
        try:
            sub_id = int(parts[1])
            verdict = parts[2].lower()
            if verdict not in ("принято", "не_принято"):
                raise ValueError()
            sub = next((s for s in data["submissions"] if s["id"] == sub_id), None)
            if not sub:
                send_message(peer_id, f"Заявка #{sub_id} не найдена.")
                return True

            if verdict == "принято":
                act = next((a for a in data["activities"] if a["name"] == sub["activity"]), None)
                reward = act["cost"] if act else 0
                sub["status"] = "принято"
                record_activity_result(data, sub["user_id"], sub["activity"], coins=reward, status="принято")
                send_message(peer_id, f"Заявка #{sub_id} принята. Начислено {reward} коинов.")
                send_message(
                    sub["user_id"],
                    f"Ваша заявка #{sub_id} по активности «{sub['activity']}» принята! Начислено {reward} ДОБРО.Коинов.",
                )
            else:
                sub["status"] = "не принято"
                save_data(data)
                send_message(peer_id, f"Заявка #{sub_id} отмечена как «не принято».")
                send_message(
                    sub["user_id"],
                    f"Ваша заявка #{sub_id} по активности «{sub['activity']}» не принята организатором.",
                )
        except ValueError:
            send_message(peer_id, "Формат: /review <id_заявки> <принято|не_принято>")
        return True

    if cmd == "/questions":
        if not data["questions"]:
            send_message(peer_id, "Вопросов от участников нет.")
        else:
            lines = ["Вопросы участников:"]
            for q in data["questions"][-15:]:
                lines.append(f"#{q['id']} | {q['user_name']} (ID {q['user_id']}): {q['text']}")
            send_message(peer_id, "\n".join(lines))
        return True

    if cmd == "/reset_coins":
        for u in data["users"].values():
            u["balance"] = 0
        save_data(data)
        send_message(peer_id, "Балансы всех участников обнулены.")
        return True

    return False


def run_bot() -> None:
    data = load_data()
    print("Бот ДОБРО.Коины запущен")

    for event in longpoll.listen():
        if event.type != VkBotEventType.MESSAGE_NEW:
            continue

        msg = event.object.message
        peer_id = msg["peer_id"]
        from_id = msg["from_id"]
        text = msg.get("text", "").strip()
        attachments = msg.get("attachments", [])

        if text in ("Начало", "/start") or text.lower() == "привет":
            ensure_user(data, from_id)
            set_user_state(data, from_id, None, draft={})
            send_message(peer_id, ABOUT_TEXT)
            continue

        user = ensure_user(data, from_id)

        if text.lower() in ("отмена", "назад", "меню"):
            set_user_state(data, from_id, None, draft={})
            send_message(peer_id, "Сценарий отменён. Выберите раздел в меню.")
            continue

        if handle_admin_command(data, peer_id, from_id, text):
            continue

        handled_by_module = False
        for handler in MODULE_HANDLERS:
            if handler(data, user, msg):
                handled_by_module = True
                break
        if handled_by_module:
            continue

        if user["state"] == "waiting_submission_activity":
            try:
                idx = int(text) - 1
                if idx < 0 or idx >= len(data["activities"]):
                    raise ValueError()
            except ValueError:
                send_message(peer_id, "Введите номер активности из списка или «Отмена».")
                continue

            activity_name = data["activities"][idx]["name"]
            set_user_state(data, from_id, "waiting_submission_proof", draft={"activity": activity_name})
            send_message(
                peer_id,
                f"Активность: «{activity_name}».\n"
                "Отправьте текст выполнения и/или прикрепите фото/видео.",
            )
            continue

        if user["state"] == "waiting_submission_proof":
            submission = {
                "id": len(data["submissions"]) + 1,
                "user_id": from_id,
                "user_name": user["name"],
                "activity": user["draft"].get("activity", "Активность"),
                "comment": text,
                "attachments_count": len(attachments),
                "status": "на проверке",
            }
            data["submissions"].append(submission)
            set_user_state(data, from_id, None, draft={})
            send_message(peer_id, f"Результат отправлен на проверку! Номер заявки: #{submission['id']}.")
            continue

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
            continue

        if text == "Мой баланс":
            send_message(peer_id, f"{user['name']}, ваш баланс: {user['balance']} ДОБРО.Коинов.")

        elif text == "Активности":
            if not data["activities"]:
                send_message(peer_id, "Список активностей пока пуст.")
            else:
                lines = ["Доступные активности:"]
                for i, act in enumerate(data["activities"], 1):
                    lines.append(f"{i}. {act['name']} — {act['cost']} коинов")
                send_message(peer_id, "\n".join(lines))

        elif text == "Мои результаты":
            if not user["completed"]:
                send_message(peer_id, "Вы ещё не выполнили ни одной активности.")
            else:
                lines = ["Ваши выполненные активности:"]
                for item in user["completed"]:
                    lines.append(f"• {item['activity']} (+{item['coins']} коинов, {item.get('status', 'выполнено')})")
                send_message(peer_id, "\n".join(lines))

        elif text == "Прислать результат":
            if not data["activities"]:
                send_message(peer_id, "Список активностей пока пуст.")
            else:
                lines = ["Выберите номер выполненной активности:"]
                for i, act in enumerate(data["activities"], 1):
                    lines.append(f"{i}. {act['name']} ({act['cost']} коинов)")
                set_user_state(data, from_id, "waiting_submission_activity", draft={})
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


if __name__ == "__main__":
    run_bot()