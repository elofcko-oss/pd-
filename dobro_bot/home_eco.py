"""Советы для дома. Просмотренные темы сохраняются до конца мероприятия."""
from .storage import now_iso
from .vk import make_keyboard, parse_payload, send_message

TITLE = "Экология дома"
TIPS = {
    "Вода": "Пока чистишь зубы, закрой кран. Открой его снова, когда понадобится ополоснуть щётку.",
    "Электричество": "Перед тем как включить чайник, отмерь воду своей кружкой. Учитывай минимальную отметку на чайнике.",
    "Еда": "Перед походом в магазин посмотри, что уже есть в холодильнике. Поставь ближе продукты, которые нужно съесть первыми.",
    "Вещи": "Осмотри одежду перед покупкой новой. Если отошла пуговица или разошёлся шов, попробуй сначала починить вещь.",
    "Стирка": "Стирай повседневные вещи при 30–40 °C и загружай барабан полностью. Так уходит заметно меньше воды и электричества.",
    "Освещение": "Заменяй перегоревшие лампы на светодиодные и протирай плафоны от пыли. Выключай свет, когда уходишь из комнаты.",
    "Техника": "Отключай зарядки и удлинитель на ночь, если приборы не работают. Даже в режиме ожидания техника тратит энергию.",
    "Сортировка": "Поставь рядом с ведром отдельный пакет для чистого пластика, бумаги или стекла. Ополаскивай и сминай тару перед сдачей.",
    "Батарейки": "Складывай севшие батарейки и старые провода в отдельную коробку дома. Раз в пару месяцев относи их в ближайший пункт приёма.",
    "Бумага": "Используй обратную сторону односторонних распечаток для черновиков и заметок. Печатай документы только тогда, когда электронного файла недостаточно.",
}


def handle_home(data, user, msg):
    text = msg.get("text", "").strip()
    payload = parse_payload(msg.get("payload"))
    active = user["state"] == "home_tips"
    opening = user["state"] is None and not payload and text.casefold() == TITLE.casefold()
    if not active and not opening:
        if "home_topic" in payload:
            send_message(msg["peer_id"], f"Открой «{TITLE}» в списке активностей.")
            return True
        return False

    event = data.get("event_number", 1)
    progress = user.get("home_tips", {})
    if progress.get("event") != event:
        progress = user["home_tips"] = {"event": event, "read": []}
    user["state"] = "home_tips"
    read = progress["read"]
    topic = payload.get("home_topic", text)
    if opening:
        reply = "Ростик на связи! С чего хочешь начать дома? Выбери тему — к каждому совету можно вернуться."
    elif isinstance(topic, str) and topic in TIPS and (not payload or payload.get("home_event") == event):
        reply = TIPS[topic]
        if topic not in read:
            read.append(topic)
            if set(TIPS).issubset(read):
                user["completed"].append({"module": "home_tips", "activity": TITLE, "status": "советы прочитаны",
                                          "event": event, "coins": 0, "created_at": now_iso()})
                reply += "\nВсе советы прочитаны. Ростик сохранил результат."
    else:
        reply = "Выбери тему из списка."
    topic_buttons = [
        (name, "positive" if name in read else "secondary", {"home_topic": name, "home_event": event})
        for name in TIPS
    ]
    buttons = [topic_buttons[i : i + 2] for i in range(0, len(topic_buttons), 2)]
    buttons.append(["Список активностей"])
    send_message(msg["peer_id"], f"{reply}\n\nПрочитано тем: {len(read)} из {len(TIPS)}.", keyboard=make_keyboard(buttons))
    return True
