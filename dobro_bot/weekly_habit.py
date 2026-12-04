"""Одно практическое задание на календарную неделю мероприятия."""
from datetime import datetime, timedelta, timezone

from .storage import now_iso
from .vk import make_keyboard, parse_payload, send_message

TITLE = "Экопривычка недели"
TASKS = {
    "Пакет из дома": "Сходи за покупками с пакетом или сумкой, которые у тебя уже есть. Отметь, для чего они пригодились.",
    "Ужин из запасов": "Найди дома продукты, которые пора использовать. Приготовь из них блюдо и запомни, что в него вошло.",
    "Вторая жизнь вещи": "Выбери вещь, которую хотел выбросить. Почини её или найди ей новое применение и опиши, что получилось.",
    "Своя бутылка": "Всю неделю бери с собой многоразовую бутылку или термос вместо покупки напитков в одноразовой таре. Расскажи, сколько раз это выручило.",
    "Без лишнего пакета": "Покупай фрукты, овощи и выпечку в свою сетку, контейнер или без фасовочного пакета. Опиши, что оказалось удобнее всего.",
    "Охота за светом": "Неделю проверяй свет и неиспользуемые зарядки перед выходом из комнаты. Заметь, в какой ситуации чаще всего забывал выключать.",
    "Короткий душ": "Попробуй закрывать кран при чистке зубов и сократить время в душе на пару минут. Поделись, легко ли это вошло в привычку.",
    "Сдать батарейки": "Собери дома севшие батарейки, старые кабели или макулатуру и сдай их в пункт приёма. Напиши, что и куда удалось сдать.",
    "Обмен вещами": "Найди книгу, настолку или вещь в хорошем состоянии, которой не пользуешься, и передай друзьям или на обмен. Расскажи, кому она пригодилась.",
    "Список перед походом": "Всю неделю ходи в магазин со списком после проверки холодильника и полок. Поделись, помогло ли это избежать лишних покупок.",
}


def week_start():
    today = datetime.now(timezone(timedelta(hours=3))).date()
    return (today - timedelta(days=today.weekday())).isoformat()


def handle_weekly(data, user, msg):
    text = msg.get("text", "").strip()
    payload = parse_payload(msg.get("payload"))
    state = user["state"]
    opening = state is None and not payload and text.casefold() == TITLE.casefold()
    active = state in ("weekly_choice", "weekly_report")
    peer = msg["peer_id"]
    if not opening and not active:
        if "habit_week" in payload:
            send_message(peer, f"Открой «{TITLE}» в списке активностей.")
            return True
        return False

    week = week_start()
    event = data.get("event_number", 1)
    period = {"habit_week": week, "event": event}
    progress = user.get("weekly_habit", {})
    if progress.get("habit_week") != week or progress.get("event") != event:
        progress = user["weekly_habit"] = period.copy()
        if active:
            send_message(peer, "Началась новая неделя или новое мероприятие. Можно выбрать новое задание.")
        user.update(state=None, draft={})
        state = None

    if progress.get("finished"):
        user.update(state=None, draft={})
        send_message(peer, f"Задание «{progress['task']}» за эту неделю выполнено. Отчёт есть в «Моих результатах».")
        return True

    current_button = payload.get("habit_week") == week and payload.get("event") == event
    valid_input = not payload or current_button
    if state == "weekly_choice" and valid_input and not progress.get("task") and text in TASKS:
        progress["task"] = text

    task = progress.get("task")
    if task is None:
        user["state"] = "weekly_choice"
        task_buttons = [(name, "secondary", period) for name in TASKS]
        buttons = [task_buttons[i : i + 2] for i in range(0, len(task_buttons), 2)]
        buttons.append(["Список активностей"])
        send_message(peer, f"Неделя с {week}. Выбери одно задание, выполни его до конца воскресенья и расскажи Ростику о результате.",
                     keyboard=make_keyboard(buttons))
        return True

    if state == "weekly_report":
        if payload:
            send_message(peer, "Напиши результат задания текстом.", keyboard=make_keyboard([["Меню"]]))
            return True
        if not 1 <= len(text) <= 500:
            send_message(peer, "Опиши результат текстом, до 500 символов.", keyboard=make_keyboard([["Меню"]]))
            return True
        user["completed"].append({
            "module": "weekly_habit", "activity": f"{TITLE} · {task}", "week": week,
            "report": text, "status": "выполнено", "coins": 0, "event": event, "created_at": now_iso(),
        })
        progress["finished"] = True
        user.update(state=None, draft={})
        send_message(peer, "Ростик записал твой отчёт в «Мои результаты». Новое задание можно выбрать в понедельник.")
        return True

    if state == "weekly_choice" and valid_input and text == "Записать результат":
        user["state"] = "weekly_report"
        send_message(peer, f"Задание «{task}». Расскажи одним сообщением, что ты сделал и что получилось.",
                     keyboard=make_keyboard([["Меню"]]))
        return True

    user["state"] = "weekly_choice"
    send_message(peer, f"Твоя привычка на неделю с {week} — «{task}».\n{TASKS[task]}\n\nПосле выполнения вернись сюда и нажми «Записать результат».",
                 keyboard=make_keyboard([[("Записать результат", "positive", period)], ["Меню"]]))
    return True
