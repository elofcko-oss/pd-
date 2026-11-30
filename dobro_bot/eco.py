import json
from uuid import uuid4

from .content import MODULES
from .storage import now_iso, save_data
from .vk import send_message


def keyboard(rows):
    return {"one_time": False, "buttons": [
        [{"action": {"type": "text", "label": label}, "color": "secondary"} for label in row]
        for row in rows
    ]}


def prompt(peer, module, draft, prefix=""):
    index = draft["step"]
    q = module.questions[index]
    numbers = [str(i) for i in range(1, len(q.choices) + 1)]
    keys = keyboard([numbers, ["Меню"]])
    for button in keys["buttons"][0]:
        button["action"]["payload"] = json.dumps({"eco": draft["attempt"], "step": index})
    options = "\n".join(f"{i}. {choice}" for i, choice in zip(numbers, q.choices))
    send_message(peer, f"{prefix}\n\n{index + 1}/{len(module.questions)}. {q.text}\n{options}".strip(), keys)


def pause_eco(user):
    if user.get("state") == "eco_module":
        draft = user["draft"]
        user.setdefault("paused_modules", {})[draft["module"]] = draft


def handle_eco(data, user, msg):
    text = msg.get("text", "").strip()
    peer = msg["peer_id"]
    event = data.get("event_number", 1)
    module = (
        next((m for m in MODULES if m.title.casefold() == text.casefold()), None)
        if user.get("state") in (None, "eco_module")
        else None
    )
    if module:
        result = next((r for r in user["completed"] if r.get("module") == module.key and r.get("event") == event), None)
        if result:
            send_message(peer, f"Ты уже прошёл «{module.title}». Результат: {result['coins']} коинов.")
            return True
        draft = user["draft"]
        if user["state"] != "eco_module" or draft.get("module") != module.key:
            pause_eco(user)
            draft = user.get("paused_modules", {}).pop(module.key, None)
            if draft is None:
                draft = {"module": module.key, "step": 0, "score": 0, "attempt": uuid4().hex}
            user.update(state="eco_module", draft=draft)
            save_data(data)
        prompt(peer, module, draft, module.intro)
        return True

    if user["state"] != "eco_module":
        raw = msg.get("payload")
        if raw:
            try:
                old = json.loads(raw) if isinstance(raw, str) else raw
            except ValueError:
                old = None
            if isinstance(old, dict) and "eco" in old:
                send_message(peer, "Этот вопрос закрыт. Открой нужный модуль в «Активностях».")
                return True
        return False
    draft = user["draft"]
    module = next(m for m in MODULES if m.key == draft["module"])
    q = module.questions[draft["step"]]
    raw = msg.get("payload") or "{}"
    try:
        payload = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        payload = None
    if (
        not isinstance(payload, dict)
        or any(k in payload for k in ("bquiz", "bpoll", "builtin_start", "auction_bid", "auction_custom"))
        or ("eco" in payload and (payload["eco"] != draft["attempt"] or payload.get("step") != draft["step"]))
    ):
        prompt(peer, module, draft, "Эта кнопка относится к другому вопросу. Вот текущий вопрос.")
        return True
    choices = [str(i) for i in range(1, len(q.choices) + 1)]
    if text not in choices:
        prompt(peer, module, draft, "Выбери номер одного из вариантов или нажми «Меню».")
        return True
    earned = q.points[int(text) - 1]
    draft.setdefault("answers", []).append({"question": q.text, "answer": q.choices[int(text) - 1], "points": earned})
    draft["score"] += earned
    draft["step"] += 1
    feedback = f"+{earned} б. {q.feedback}"
    if draft["step"] < len(module.questions):
        save_data(data)
        prompt(peer, module, draft, feedback)
        return True

    score = draft["score"]
    summary = f"«{module.title}»: {score} из {module.maximum}."
    if module.key == "habits":
        if score == module.maximum:
            summary += " У тебя уже есть привычки, которыми можно поделиться с друзьями."
        elif score:
            summary += " Выбери один совет из теста и попробуй его на этой неделе."
        else:
            summary += " Начни с малого: возьми завтра в магазин пакет из дома."
    user["balance"] += score
    user["completed"].append({"module": module.key, "event": event, "activity": module.title,
                              "status": "выполнено", "coins": score, "answers": draft["answers"],
                              "maximum": module.maximum, "created_at": now_iso()})
    user.update(state=None, draft={})
    save_data(data)
    send_message(peer, f"{feedback}\n\n{summary}\nНачислено {score} ДОБРО.Коинов. Баланс: {user['balance']}.")
    return True
