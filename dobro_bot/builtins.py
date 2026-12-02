"""Встроенные активности организатора: викторины, опросы и фотокроссы."""
from typing import Any, Optional
from uuid import uuid4

from .content import MODULES
from .home_eco import TITLE as HOME_TITLE
from .weekly_habit import TITLE as WEEKLY_TITLE
from .eco import pause_eco
from .forum import extract_proof_notes, extract_proof_urls, proof_attachments
from .storage import next_id, now_iso, save_data, set_user_state, user_admin_ref
from .vk import (
    MAIN_KEYBOARD,
    make_inline_keyboard,
    make_keyboard,
    notify_admins,
    parse_payload,
    send_message,
)

KIND_LABELS = {
    "quiz": "Викторина",
    "poll": "Опрос",
    "photocross": "Фотокросс",
}


def builtin_limit_label(item: dict[str, Any]) -> str:
    limit = item.get("max_per_event")
    if not limit or int(limit) <= 0:
        return "можно выполнять несколько раз"
    limit = int(limit)
    if limit == 1:
        return "1 раз за мероприятие"
    return f"до {limit} раз за мероприятие"


def builtin_max_coins(item: dict[str, Any]) -> int:
    if item["kind"] == "quiz":
        return int(item["reward"]) * len(item.get("questions", []))
    return int(item["reward"])


def enabled_builtins(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [b for b in data.get("builtin_activities", []) if b.get("enabled", True)]


def find_builtin(data: dict[str, Any], builtin_id: int) -> Optional[dict[str, Any]]:
    return next((b for b in data.get("builtin_activities", []) if b["id"] == builtin_id), None)


def builtin_attempts_used(data: dict[str, Any], user: dict[str, Any], item: dict[str, Any]) -> int:
    event = data.get("event_number", 1)
    bid = item["id"]
    if item["kind"] == "photocross":
        return sum(
            1
            for s in data["submissions"]
            if s["user_id"] == user["user_id"]
            and s.get("builtin_id") == bid
            and s.get("event", 1) == event
            and s["status"] in ("на проверке", "принято")
        )
    return sum(
        1
        for r in user.get("completed", [])
        if r.get("builtin_id") == bid and r.get("event", 1) == event
    )


def start_builtin_wizard(data: dict[str, Any], peer_id: int, from_id: int, kind: str) -> None:
    label = KIND_LABELS[kind]
    draft = {"kind": kind}
    set_user_state(data, from_id, "admin_builtin_title", draft=draft)
    send_message(
        peer_id,
        f"Создание встроенной активности ({label}).\n"
        "Шаг 1/3. Введите название (или «Отмена»):",
        keyboard=make_keyboard([["Отмена"]]),
    )


def _reserved_titles(data: dict[str, Any]) -> set[str]:
    names = {m.title.casefold() for m in MODULES}
    names.update((HOME_TITLE.casefold(), WEEKLY_TITLE.casefold()))
    for row in MAIN_KEYBOARD["buttons"]:
        for btn in row:
            names.add(btn["action"]["label"].casefold())
    for item in data.get("builtin_activities", []):
        names.add(item["title"].casefold())
    return names


def _parse_quiz_question(text: str) -> tuple[Optional[dict[str, Any]], str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    correct: Optional[int] = None
    feedback = ""
    body: list[str] = []
    for line in lines:
        low = line.casefold()
        if low.startswith("ответ:"):
            raw = line.split(":", 1)[1].strip()
            try:
                correct = int(raw)
            except ValueError:
                return None, "В строке «Ответ:» укажите номер правильного варианта цифрой (например, Ответ: 2)."
        elif low.startswith("пояснение:"):
            feedback = line.split(":", 1)[1].strip()
        else:
            body.append(line)
    if len(body) < 3:
        return None, (
            "Нужны минимум 1 строка с вопросом, 2 варианта ответа и строка «Ответ: <номер>».\n"
            "Пример:\nСколько дней длится форум?\nОдин день\nТри дня\nОтвет: 2\nПояснение: Форум идёт три дня."
        )
    question_text = body[0]
    choices = body[1:]
    if len(choices) > 6:
        return None, "Максимум 6 вариантов ответа на один вопрос."
    if correct is None or correct < 1 or correct > len(choices):
        return None, f"Укажите строку «Ответ: <номер от 1 до {len(choices)}>»."
    return {"text": question_text, "choices": choices, "correct": correct, "feedback": feedback}, ""


def _parse_poll_question(text: str) -> tuple[Optional[dict[str, Any]], str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None, "Введите текст вопроса."
    question_text = lines[0]
    choices = lines[1:]
    if len(choices) == 1:
        return None, "Для вопроса с выбором укажите минимум 2 варианта (по одному на строке), либо 1 строку для открытого вопроса."
    if len(choices) > 6:
        return None, "Максимум 6 вариантов ответа на один вопрос."
    return {"text": question_text, "choices": choices}, ""


def handle_builtin_wizard(data: dict[str, Any], user: dict[str, Any], msg: dict[str, Any]) -> bool:
    state = user.get("state") or ""
    if not state.startswith("admin_builtin_"):
        return False

    peer_id = msg["peer_id"]
    from_id = msg["from_id"]
    text = msg.get("text", "").strip()
    draft = user.get("draft") or {}
    kind = draft.get("kind", "quiz")
    label = KIND_LABELS.get(kind, "Активность")

    if state == "admin_builtin_title":
        clean_title = " ".join(text.split())
        if not clean_title:
            send_message(peer_id, "Введите непустое название или «Отмена».", keyboard=make_keyboard([["Отмена"]]))
            return True
        if clean_title.casefold() in _reserved_titles(data):
            send_message(peer_id, "Такое название уже занято. Введите другое название.", keyboard=make_keyboard([["Отмена"]]))
            return True
        draft["title"] = clean_title
        set_user_state(data, from_id, "admin_builtin_meta", draft=draft)
        if kind == "quiz":
            hint = (
                "Шаг 2/3. Укажите награду за каждый верный ответ (в коинах) и при желании лимит прохождений через пробел.\n"
                "Лимит: 1 — один раз за мероприятие (по умолчанию), 0 — можно повторять, N — до N раз.\n"
                "Пример: 10 или 10 1"
            )
        elif kind == "poll":
            hint = (
                "Шаг 2/3. Укажите награду за прохождение опроса (в коинах) и при желании лимит прохождений через пробел.\n"
                "Лимит: 1 — один раз за мероприятие (по умолчанию), 0 — можно повторять.\n"
                "Пример: 15 или 15 1"
            )
        else:
            hint = (
                "Шаг 2/3. Укажите награду за выполнение фотокросса (в коинах) и при желании лимит прохождений через пробел.\n"
                "Лимит: 1 — один раз за мероприятие (по умолчанию), 0 — можно повторять.\n"
                "Пример: 100 или 100 1"
            )
        send_message(peer_id, hint, keyboard=make_keyboard([["Отмена"]]))
        return True

    if state == "admin_builtin_meta":
        parts = text.split()
        try:
            if not parts or len(parts) > 2:
                raise ValueError()
            reward = int(parts[0])
            limit = int(parts[1]) if len(parts) == 2 else 1
            if reward < 0 or limit < 0:
                raise ValueError()
        except ValueError:
            send_message(peer_id, "Введите число (награда) или два числа через пробел (награда и лимит). Пример: 20 1", keyboard=make_keyboard([["Отмена"]]))
            return True
        draft["reward"] = reward
        draft["max_per_event"] = None if limit == 0 else limit
        draft["questions"] = []
        draft["tasks"] = []
        set_user_state(data, from_id, "admin_builtin_item", draft=draft)
        if kind == "quiz":
            prompt_text = (
                "Шаг 3/3. Отправьте вопрос №1 в формате (каждая строка отдельно):\n"
                "Текст вопроса\n"
                "Вариант 1\n"
                "Вариант 2\n"
                "Ответ: 1\n"
                "Пояснение: необязательный комментарий\n\n"
                "После добавления всех вопросов нажмите «Готово»."
            )
        elif kind == "poll":
            prompt_text = (
                "Шаг 3/3. Отправьте вопрос №1 для опроса:\n"
                "• С вариантами — 1-я строка вопрос, ниже варианты (по одному на строке).\n"
                "• Открытый вопрос — просто одна строка с текстом вопроса.\n\n"
                "После добавления всех вопросов нажмите «Готово»."
            )
        else:
            prompt_text = (
                "Шаг 3/3. Отправьте текст фотозадания №1.\n"
                "Можно добавить несколько заданий по очереди. Когда закончите — нажмите «Готово»."
            )
        send_message(peer_id, prompt_text, keyboard=make_keyboard([["Готово"], ["Отмена"]]))
        return True

    if state == "admin_builtin_item":
        if text.casefold() in ("готово", "завершить", "сохранить"):
            items = draft["tasks"] if kind == "photocross" else draft["questions"]
            if not items:
                send_message(peer_id, "Добавьте хотя бы один пункт перед сохранением (или нажмите «Отмена»).", keyboard=make_keyboard([["Отмена"]]))
                return True
            bid = data.get("next_builtin_id", 1)
            data["next_builtin_id"] = bid + 1
            record = {
                "id": bid,
                "kind": kind,
                "title": draft["title"],
                "enabled": True,
                "reward": draft["reward"],
                "max_per_event": draft["max_per_event"],
                "questions": draft["questions"],
                "tasks": draft["tasks"],
                "responses": [],
            }
            data["builtin_activities"].append(record)
            set_user_state(data, from_id, None, draft={})
            count_word = f"заданий: {len(record['tasks'])}" if kind == "photocross" else f"вопросов: {len(record['questions'])}"
            from .admin import ADMIN_KEYBOARD
            send_message(
                peer_id,
                f"Создана встроенная активность #{bid} [{label}]: «{record['title']}».\n"
                f"Количество {count_word}, награда: до {builtin_max_coins(record)} коинов ({builtin_limit_label(record)}).\n"
                "Активность уже доступна участникам в разделе «Активности».",
                keyboard=ADMIN_KEYBOARD,
            )
            return True

        if kind == "quiz":
            parsed, err = _parse_quiz_question(text)
            if err:
                send_message(peer_id, err, keyboard=make_keyboard([["Готово"], ["Отмена"]]))
                return True
            draft["questions"].append(parsed)
            num = len(draft["questions"])
            save_data(data)
            send_message(
                peer_id,
                f"Вопрос #{num} добавлен: «{parsed['text']}» (правильный вариант #{parsed['correct']}).\n"
                f"Отправьте вопрос #{num + 1} или нажмите «Готово».",
                keyboard=make_keyboard([["Готово"], ["Отмена"]]),
            )
            return True

        if kind == "poll":
            parsed, err = _parse_poll_question(text)
            if err:
                send_message(peer_id, err, keyboard=make_keyboard([["Готово"], ["Отмена"]]))
                return True
            draft["questions"].append(parsed)
            num = len(draft["questions"])
            qtype = f"вариантов: {len(parsed['choices'])}" if parsed["choices"] else "свободный ответ"
            save_data(data)
            send_message(
                peer_id,
                f"Вопрос #{num} добавлен ({qtype}): «{parsed['text']}».\n"
                f"Отправьте вопрос #{num + 1} или нажмите «Готово».",
                keyboard=make_keyboard([["Готово"], ["Отмена"]]),
            )
            return True

        # photocross
        if not text:
            send_message(peer_id, "Введите текст фотозадания или нажмите «Готово».", keyboard=make_keyboard([["Готово"], ["Отмена"]]))
            return True
        draft["tasks"].append(text)
        num = len(draft["tasks"])
        save_data(data)
        send_message(
            peer_id,
            f"Фотозадание #{num} добавлено: «{text}».\n"
            f"Отправьте задание #{num + 1} или нажмите «Готово».",
            keyboard=make_keyboard([["Готово"], ["Отмена"]]),
        )
        return True

    return False


def format_builtins_list(data: dict[str, Any]) -> str:
    items = data.get("builtin_activities", [])
    if not items:
        return (
            "Встроенных активностей организатора пока нет.\n"
            "Создать: /new_quiz (викторина), /new_poll (опрос), /new_photocross (фотокросс)."
        )
    lines = ["Встроенные активности организатора:"]
    for item in items:
        label = KIND_LABELS.get(item["kind"], item["kind"])
        status = "вкл" if item.get("enabled", True) else "выкл"
        if item["kind"] == "photocross":
            details = f"заданий: {len(item.get('tasks', []))}, награда: {item['reward']} коинов"
        elif item["kind"] == "quiz":
            details = f"вопросов: {len(item.get('questions', []))}, до {builtin_max_coins(item)} коинов"
        else:
            details = f"вопросов: {len(item.get('questions', []))}, награда: {item['reward']} коинов"
        lines.append(
            f"#{item['id']} [{label} · {status}] «{item['title']}» — {details} ({builtin_limit_label(item)})"
        )
    lines.append("\nУправление: /toggle_builtin <id>, /del_builtin <id>, /builtin_results <id>")
    return "\n".join(lines)


def format_builtin_results(data: dict[str, Any], builtin_id: int) -> str:
    item = find_builtin(data, builtin_id)
    if not item:
        return f"Встроенная активность #{builtin_id} не найдена."
    label = KIND_LABELS.get(item["kind"], item["kind"])
    lines = [f"Результаты #{item['id']} [{label}] «{item['title']}»:"]

    if item["kind"] == "photocross":
        subs = [s for s in data["submissions"] if s.get("builtin_id") == builtin_id]
        if not subs:
            lines.append("Отправленных фотокроссов пока нет.")
            return "\n".join(lines)
        for s in subs[-20:]:
            lines.append(f"• Заявка #{s['id']} | {s['user_name']} (ID {s['user_id']}) — {s['status']} (вложений: {s['attachments_count']})")
        return "\n".join(lines)

    responses = item.get("responses", [])
    if not responses:
        lines.append("Прохождений пока нет.")
        return "\n".join(lines)

    lines.append(f"Всего прохождений: {len(responses)}")
    if item["kind"] == "quiz":
        avg = sum(r.get("score", 0) for r in responses) / len(responses)
        lines.append(f"Средний результат: {avg:.1f} из {builtin_max_coins(item)} коинов")
        for r in responses[-20:]:
            lines.append(f"• {r['user_name']} (ID {r['user_id']}): {r.get('score', 0)} из {builtin_max_coins(item)} коинов")
    else:
        for idx, q in enumerate(item.get("questions", []), 1):
            lines.append(f"\n{idx}. {q['text']}")
            answers = [r["answers"][idx - 1]["answer"] for r in responses if len(r.get("answers", [])) >= idx]
            if q.get("choices"):
                for choice in q["choices"]:
                    count = sum(1 for a in answers if a == choice)
                    lines.append(f"   — {choice}: {count}")
            else:
                for r in responses[-15:]:
                    if len(r.get("answers", [])) >= idx:
                        lines.append(f"   — {r['user_name']}: {r['answers'][idx - 1]['answer']}")
    return "\n".join(lines)


def _send_quiz_question(peer_id: int, item: dict[str, Any], draft: dict[str, Any], prefix: str = "") -> None:
    step = draft["step"]
    q = item["questions"][step]
    nums = [
        (str(i), "secondary", {"bquiz": draft["attempt"], "step": step})
        for i in range(1, len(q["choices"]) + 1)
    ]
    kb = make_keyboard([nums, ["Отмена", "Меню"]])
    opts = "\n".join(f"{i}. {c}" for i, c in enumerate(q["choices"], 1))
    body = f"{step + 1}/{len(item['questions'])}. {q['text']}\n{opts}"
    text = f"{prefix}\n\n{body}".strip() if prefix else body
    send_message(peer_id, text, keyboard=kb)


def _send_poll_question(peer_id: int, item: dict[str, Any], draft: dict[str, Any], prefix: str = "") -> None:
    step = draft["step"]
    q = item["questions"][step]
    if q.get("choices"):
        nums = [
            (str(i), "secondary", {"bpoll": draft["attempt"], "step": step})
            for i in range(1, len(q["choices"]) + 1)
        ]
        kb = make_keyboard([nums, ["Отмена", "Меню"]])
        opts = "\n".join(f"{i}. {c}" for i, c in enumerate(q["choices"], 1))
        body = f"{step + 1}/{len(item['questions'])}. {q['text']}\n{opts}"
    else:
        kb = make_keyboard([["Отмена", "Меню"]])
        body = f"{step + 1}/{len(item['questions'])}. {q['text']}\nНапишите ваш ответ сообщением:"
    text = f"{prefix}\n\n{body}".strip() if prefix else body
    send_message(peer_id, text, keyboard=kb)


def _send_photocross_task(peer_id: int, item: dict[str, Any], draft: dict[str, Any], prefix: str = "") -> None:
    step = draft["step"]
    task = item["tasks"][step]
    kb = make_keyboard([["Отмена", "Меню"]])
    body = (
        f"Фотокросс «{item['title']}» — задание {step + 1}/{len(item['tasks'])}:\n"
        f"{task}\n\nПрикрепите фото, видео или документ (можно с подписью)."
    )
    text = f"{prefix}\n\n{body}".strip() if prefix else body
    send_message(peer_id, text, keyboard=kb)


def _start_builtin_for_user(data: dict[str, Any], user: dict[str, Any], peer_id: int, item: dict[str, Any]) -> None:
    if not item.get("enabled", True):
        send_message(peer_id, f"Активность «{item['title']}» сейчас закрыта организаторами.")
        return

    limit = item.get("max_per_event")
    if limit and int(limit) > 0:
        used = builtin_attempts_used(data, user, item)
        if used >= int(limit):
            if int(limit) == 1:
                send_message(peer_id, f"Вы уже проходили «{item['title']}» на этом мероприятии.")
            else:
                send_message(peer_id, f"По активности «{item['title']}» достигнут лимит ({limit} раз за мероприятие).")
            return

    pause_eco(user)
    draft: dict[str, Any] = {
        "builtin_id": item["id"],
        "step": 0,
        "attempt": uuid4().hex,
        "answers": [],
        "score": 0,
        "collected": [],
    }
    state_name = f"builtin_{item['kind']}"
    set_user_state(data, user["user_id"], state_name, draft=draft)

    if item["kind"] == "quiz":
        intro = f"Викторина «{item['title']}». За каждый верный ответ: {item['reward']} коинов (максимум {builtin_max_coins(item)})."
        _send_quiz_question(peer_id, item, draft, intro)
    elif item["kind"] == "poll":
        intro = f"Опрос «{item['title']}». Награда за прохождение: {item['reward']} ДОБРО.Коинов."
        _send_poll_question(peer_id, item, draft, intro)
    else:
        intro = f"Старт фотокросса «{item['title']}»! Заданий: {len(item['tasks'])}, награда после проверки: {item['reward']} ДОБРО.Коинов."
        _send_photocross_task(peer_id, item, draft, intro)


def handle_builtin(data: dict[str, Any], user: dict[str, Any], msg: dict[str, Any]) -> bool:
    peer_id = msg["peer_id"]
    from_id = msg["from_id"]
    text = msg.get("text", "").strip()
    attachments = msg.get("attachments", [])
    payload = parse_payload(msg.get("payload"))

    # 1. Запуск по кнопке (payload) или по точному названию
    if "builtin_start" in payload:
        try:
            bid = int(payload["builtin_start"])
        except (TypeError, ValueError):
            return False
        item = find_builtin(data, bid)
        if not item:
            send_message(peer_id, "Эта активность больше недоступна. Откройте раздел «Активности» для обновления списка.")
            return True
        _start_builtin_for_user(data, user, peer_id, item)
        return True

    state = user.get("state") or ""
    if not state.startswith("builtin_"):
        # Проверка нажатия устаревших кнопок викторины/опроса
        if "bquiz" in payload or "bpoll" in payload:
            send_message(peer_id, "Этот вопрос уже закрыт. Выберите активность в разделе «Активности».")
            return True
        # Запуск по названию встроенной активности (если пользователь ввёл его текстом)
        if not state:
            match = next((b for b in enabled_builtins(data) if b["title"].casefold() == text.casefold()), None)
            if match:
                _start_builtin_for_user(data, user, peer_id, match)
                return True
        return False

    draft = user.get("draft") or {}
    item = find_builtin(data, draft.get("builtin_id", -1))
    if not item or not item.get("enabled", True):
        set_user_state(data, from_id, None, draft={})
        send_message(peer_id, "Эта активность была снята или отключена организаторами.")
        return True

    event = data.get("event_number", 1)

    if state == "builtin_quiz":
        if (
            any(k in payload for k in ("bpoll", "eco"))
            or ("bquiz" in payload and (payload["bquiz"] != draft["attempt"] or payload.get("step") != draft["step"]))
        ):
            _send_quiz_question(peer_id, item, draft, "Эта кнопка относится к другому вопросу. Вот текущий:")
            return True
        q = item["questions"][draft["step"]]
        choices = [str(i) for i in range(1, len(q["choices"]) + 1)]
        if text not in choices:
            _send_quiz_question(peer_id, item, draft, "Выберите номер варианта или нажмите «Отмена».")
            return True
        chosen = int(text)
        is_correct = chosen == q["correct"]
        earned = int(item["reward"]) if is_correct else 0
        draft["score"] += earned
        draft["answers"].append({
            "question": q["text"],
            "answer": q["choices"][chosen - 1],
            "correct": is_correct,
            "points": earned,
        })
        draft["step"] += 1
        if is_correct:
            fb = f"Верно! +{earned} коинов."
        else:
            fb = f"Неверно. Правильный ответ: {q['correct']}. {q['choices'][q['correct'] - 1]}."
        if q.get("feedback"):
            fb += f" {q['feedback']}"

        if draft["step"] < len(item["questions"]):
            save_data(data)
            _send_quiz_question(peer_id, item, draft, fb)
            return True

        score = draft["score"]
        max_coins = builtin_max_coins(item)
        user["balance"] += score
        user["completed"].append({
            "builtin_id": item["id"],
            "event": event,
            "activity": item["title"],
            "status": "выполнено",
            "coins": score,
            "maximum": max_coins,
            "answers": draft["answers"],
            "created_at": now_iso(),
        })
        item.setdefault("responses", []).append({
            "user_id": from_id,
            "user_name": user["name"],
            "event": event,
            "score": score,
            "answers": draft["answers"],
            "created_at": now_iso(),
        })
        set_user_state(data, from_id, None, draft={})
        send_message(
            peer_id,
            f"{fb}\n\nВикторина «{item['title']}» завершена: {score} из {max_coins} коинов.\n"
            f"Начислено {score} ДОБРО.Коинов. Текущий баланс: {user['balance']}.",
        )
        return True

    if state == "builtin_poll":
        q = item["questions"][draft["step"]]
        if q.get("choices"):
            if (
                any(k in payload for k in ("bquiz", "eco"))
                or ("bpoll" in payload and (payload["bpoll"] != draft["attempt"] or payload.get("step") != draft["step"]))
            ):
                _send_poll_question(peer_id, item, draft, "Эта кнопка относится к другому вопросу. Вот текущий:")
                return True
            choices = [str(i) for i in range(1, len(q["choices"]) + 1)]
            if text not in choices:
                _send_poll_question(peer_id, item, draft, "Выберите номер варианта или нажмите «Отмена».")
                return True
            answer_text = q["choices"][int(text) - 1]
        else:
            if not text:
                _send_poll_question(peer_id, item, draft, "Напишите текстовый ответ на вопрос или нажмите «Отмена».")
                return True
            answer_text = text

        draft["answers"].append({"question": q["text"], "answer": answer_text})
        draft["step"] += 1
        if draft["step"] < len(item["questions"]):
            save_data(data)
            _send_poll_question(peer_id, item, draft, "Ответ принят!")
            return True

        reward = int(item["reward"])
        user["balance"] += reward
        user["completed"].append({
            "builtin_id": item["id"],
            "event": event,
            "activity": item["title"],
            "status": "выполнено",
            "coins": reward,
            "created_at": now_iso(),
        })
        item.setdefault("responses", []).append({
            "user_id": from_id,
            "user_name": user["name"],
            "event": event,
            "answers": draft["answers"],
            "created_at": now_iso(),
        })
        set_user_state(data, from_id, None, draft={})
        send_message(
            peer_id,
            f"Спасибо за участие в опросе «{item['title']}»!\n"
            f"Начислено {reward} ДОБРО.Коинов. Текущий баланс: {user['balance']}.",
        )
        return True

    if state == "builtin_photocross":
        refs = proof_attachments(attachments, msg.get("fwd_messages"), msg.get("reply_message"))
        if not refs:
            _send_photocross_task(peer_id, item, draft, "Для фотокросса нужно прикрепить хотя бы одно фото, видео или документ.")
            return True
        extra_notes = extract_proof_notes(attachments, msg.get("fwd_messages"), msg.get("reply_message"))
        urls = extract_proof_urls(attachments, msg.get("fwd_messages"), msg.get("reply_message"))
        caption_text = " ".join([p for p in [text, *extra_notes] if p])
        task_text = item["tasks"][draft["step"]]
        draft["collected"].append({
            "task": task_text,
            "comment": caption_text,
            "attachments": refs,
            "urls": urls,
            "cmid": msg.get("conversation_message_id"),
        })
        draft["step"] += 1
        if draft["step"] < len(item["tasks"]):
            save_data(data)
            _send_photocross_task(peer_id, item, draft, f"Задание {draft['step']}/{len(item['tasks'])} принято!")
            return True

        all_refs: list[str] = []
        all_urls: list[str] = []
        all_cmids: list[int] = []
        comment_lines: list[str] = []
        for idx, entry in enumerate(draft["collected"], 1):
            all_refs.extend(entry["attachments"])
            all_urls.extend(entry.get("urls", []))
            if entry.get("cmid"):
                all_cmids.append(entry["cmid"])
            caption = f" — {entry['comment']}" if entry["comment"] else ""
            comment_lines.append(f"{idx}. {entry['task']}{caption} (файлов: {len(entry['attachments'])})")

        submission = {
            "id": next_id(data["submissions"]),
            "user_id": from_id,
            "user_name": user["name"],
            "activity": f"Фотокросс: {item['title']}",
            "builtin_id": item["id"],
            "comment": "\n".join(comment_lines),
            "attachments_count": len(all_refs),
            "attachments": all_refs,
            "attachment_urls": all_urls,
            "source_peer_id": peer_id,
            "source_cmids": all_cmids,
            "event": event,
            "cost": int(item["reward"]),
            "status": "на проверке",
            "created_at": now_iso(),
        }
        data["submissions"].append(submission)
        set_user_state(data, from_id, None, draft={})
        send_message(
            peer_id,
            f"Фотокросс «{item['title']}» отправлен на проверку организаторам! Номер заявки: #{submission['id']}.",
        )
        sid = submission["id"]
        inline_kb = make_inline_keyboard([
            [(f"Показать #{sid}", "primary", {"admin_cmd": f"/proof {sid}"})],
            [
                (f"Принять #{sid}", "positive", {"admin_cmd": f"/review {sid} принято"}),
                (f"Отклонить #{sid}", "negative", {"admin_reject": sid}),
            ],
        ])
        notify_admins(
            f"Новая заявка #{sid} (фотокросс) от {user_admin_ref(from_id, user['name'])}\n"
            f"Время: {submission['created_at']}\n"
            f"Задание: «{submission['activity']}» ({submission['cost']} коинов)\n"
            f"Вложений: {submission['attachments_count']}\n"
            f"{submission['comment']}\n\n"
            f"Посмотреть: /proof {sid}\n"
            f"Принять: /review {sid} принято\n"
            f"Отклонить: /review {sid} не_принято <причина>",
            keyboard=inline_kb,
        )
        return True

    return False
