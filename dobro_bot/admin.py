from typing import Any, Optional

from .auction import (
    cancel_auction,
    finish_auction,
    format_auction_status,
    format_leaderboard,
    start_auction,
)
from .builtins import (
    KIND_LABELS,
    find_builtin,
    format_builtin_results,
    format_builtins_list,
    handle_builtin_wizard,
    start_builtin_wizard,
)
from .config import ADMIN_IDS
from .export import export_participants_csv, export_submissions_csv
from .forum import activity_limit_label, add_catalog
from .storage import (
    change_coins,
    create_snapshot,
    ensure_user,
    log_admin_action,
    now_iso,
    record_activity_result,
    result_history,
    save_data,
    set_user_state,
    user_admin_ref,
)
from .vk import (
    make_inline_keyboard,
    make_keyboard,
    parse_payload,
    send_message,
    upload_doc_to_vk,
)

ADMIN_KEYBOARD = make_keyboard([
    [
        ("Заявки", "primary", {"admin_cmd": "/submissions"}),
        ("Вопросы", "primary", {"admin_cmd": "/questions"}),
    ],
    [
        ("Рейтинг", "secondary", {"admin_cmd": "/top"}),
        ("Аукцион", "secondary", {"admin_cmd": "/auction_status"}),
    ],
    [
        ("Встроенные активности", "secondary", {"admin_cmd": "/builtins"}),
        ("Экспорт CSV", "secondary", {"admin_cmd": "/export"}),
    ],
    [
        ("+ Викторина", "positive", {"admin_cmd": "/new_quiz"}),
        ("+ Опрос", "positive", {"admin_cmd": "/new_poll"}),
        ("+ Фотокросс", "positive", {"admin_cmd": "/new_photocross"}),
    ],
    [
        ("Аудит", "secondary", {"admin_cmd": "/audit"}),
        ("Справка", "secondary", {"admin_cmd": "/help"}),
        "Меню",
    ],
])


def _reply_admin(
    peer_id: int,
    text: str,
    *,
    attachments: Optional[list[str]] = None,
) -> None:
    send_message(peer_id, text, keyboard=ADMIN_KEYBOARD, attachments=attachments)


def _parse_limit(raw: str) -> Optional[int]:
    val = raw.strip().casefold()
    if val in ("", "0", "много", "безлимит", "неограниченно", "repeat", "unlimited"):
        return None
    num = int(val)
    if num < 0:
        raise ValueError()
    return None if num == 0 else num


def _parse_act_tail(tail: str) -> tuple[str, Optional[str], Optional[int], bool, bool]:
    """Разбирает '<название> [| <инструкция> [| <лимит>]]'."""
    segments = [seg.strip() for seg in tail.split("|")]
    if len(segments) > 3:
        raise ValueError()
    name = segments[0]
    has_instructions = len(segments) >= 2
    instructions = segments[1] if has_instructions else None
    has_limit = len(segments) == 3
    limit = _parse_limit(segments[2]) if has_limit else None
    return name, instructions, limit, has_instructions, has_limit


def _apply_review(
    data: dict[str, Any],
    peer_id: int,
    admin_id: int,
    sub_id: int,
    verdict: str,
    review_comment: str = "",
) -> None:
    sub = next((s for s in data["submissions"] if s["id"] == sub_id), None)
    if not sub:
        _reply_admin(peer_id, f"Заявка #{sub_id} не найдена.")
        return

    if sub["status"] != "на проверке":
        _reply_admin(peer_id, f"Заявка #{sub_id} уже обработана ({sub['status']}).")
        return

    if review_comment:
        sub["review_comment"] = review_comment
    sub["reviewed_at"] = now_iso()
    sub["reviewed_by"] = admin_id

    if verdict == "принято":
        act = next((a for a in data["activities"] if a["name"] == sub["activity"]), None)
        reward = sub.get("cost")
        if reward is None:
            reward = act["cost"] if act else 0
        sub["status"] = "принято"
        record_activity_result(data, sub["user_id"], sub["activity"], coins=reward, status="принято")
        log_admin_action(data, admin_id, "review_accept", f"sub #{sub_id} user={sub['user_id']} +{reward}")
        _reply_admin(peer_id, f"Заявка #{sub_id} принята. Начислено {reward} коинов.")
        note = f"\nКомментарий организатора: {review_comment}" if review_comment else ""
        send_message(
            sub["user_id"],
            f"Ваша заявка #{sub_id} по активности «{sub['activity']}» принята! Начислено {reward} ДОБРО.Коинов.{note}",
            keyboard=None,
        )
    else:
        sub["status"] = "не принято"
        log_admin_action(data, admin_id, "review_reject", f"sub #{sub_id} user={sub['user_id']} {review_comment}".strip())
        save_data(data)
        _reply_admin(peer_id, f"Заявка #{sub_id} отмечена как «не принято».")
        note = f"\nПричина: {review_comment}" if review_comment else ""
        send_message(
            sub["user_id"],
            f"Ваша заявка #{sub_id} по активности «{sub['activity']}» не принята организатором.{note}",
            keyboard=None,
        )


def _apply_answer(
    data: dict[str, Any],
    peer_id: int,
    admin_id: int,
    q_id: int,
    answer_text: str,
) -> None:
    question = next((q for q in data["questions"] if q["id"] == q_id), None)
    if not question:
        _reply_admin(peer_id, f"Вопрос #{q_id} не найден.")
        return
    question["status"] = "отвечен"
    question["answer"] = answer_text
    question["answered_by"] = admin_id
    question["answered_at"] = now_iso()
    log_admin_action(data, admin_id, "answer", f"question #{q_id} user={question['user_id']}")
    save_data(data)
    send_message(
        question["user_id"],
        f"Ответ организатора на ваш вопрос #{q_id}:\n«{question['text']}»\n\n{answer_text}",
        keyboard=None,
    )
    _reply_admin(
        peer_id,
        f"Ответ на вопрос #{q_id} отправлен участнику {question['user_name']} (ID {question['user_id']}).",
    )


def handle_admin_command(
    data: dict[str, Any],
    peer_id: int,
    from_id: int,
    text: str,
    msg: Optional[dict[str, Any]] = None,
) -> bool:
    if from_id not in ADMIN_IDS:
        return False

    payload = parse_payload(msg.get("payload")) if msg else {}
    user = ensure_user(data, from_id)

    # Inline-кнопки модерации и ответов (работают только в ЛС сообщества)
    if peer_id == from_id:
        if "admin_reject" in payload:
            try:
                sub_id = int(payload["admin_reject"])
            except (TypeError, ValueError):
                return True
            sub = next((s for s in data["submissions"] if s["id"] == sub_id), None)
            if not sub:
                _reply_admin(peer_id, f"Заявка #{sub_id} не найдена.")
                return True
            if sub["status"] != "на проверке":
                _reply_admin(peer_id, f"Заявка #{sub_id} уже обработана ({sub['status']}).")
                return True
            set_user_state(data, from_id, "admin_reject_reason", draft={"sub_id": sub_id})
            send_message(
                peer_id,
                f"Укажите причину отклонения заявки #{sub_id} («{sub['activity']}» от {sub['user_name']})\n"
                "или нажмите «Без причины» / «Отмена»:",
                keyboard=make_keyboard([["Без причины"], ["Отмена"]]),
            )
            return True

        if "admin_answer" in payload:
            try:
                q_id = int(payload["admin_answer"])
            except (TypeError, ValueError):
                return True
            question = next((q for q in data["questions"] if q["id"] == q_id), None)
            if not question:
                _reply_admin(peer_id, f"Вопрос #{q_id} не найден.")
                return True
            set_user_state(data, from_id, "admin_answer_question", draft={"q_id": q_id})
            send_message(
                peer_id,
                f"Напишите ответ на вопрос #{q_id} от {question['user_name']}:\n«{question['text']}»\n\n"
                "Или нажмите «Отмена»:",
                keyboard=make_keyboard([["Отмена"]]),
            )
            return True

        if "admin_cmd" in payload:
            text = str(payload["admin_cmd"])

    if not text.startswith("/"):
        if peer_id == from_id and msg is not None:
            state = user.get("state") or ""
            if state == "admin_reject_reason":
                sub_id = (user.get("draft") or {}).get("sub_id")
                reason = "" if text.casefold() in ("без причины", "-") else text
                set_user_state(data, from_id, None, draft={})
                if sub_id is not None:
                    _apply_review(data, peer_id, from_id, int(sub_id), "не_принято", reason)
                return True
            if state == "admin_answer_question":
                q_id = (user.get("draft") or {}).get("q_id")
                if not text:
                    send_message(peer_id, "Напишите текст ответа или нажмите «Отмена».", keyboard=make_keyboard([["Отмена"]]))
                    return True
                set_user_state(data, from_id, None, draft={})
                if q_id is not None:
                    _apply_answer(data, peer_id, from_id, int(q_id), text)
                return True
            if state.startswith("admin_"):
                return handle_builtin_wizard(data, user, msg)
        return False

    parts = text.split()
    cmd = parts[0].lower()

    if peer_id != from_id:
        send_message(peer_id, "Команды организатора доступны в личных сообщениях сообщества.", keyboard=None)
        return True

    if (user.get("state") or "").startswith("admin_"):
        set_user_state(data, from_id, None, draft={})

    if cmd == "/admin":
        send_message(
            peer_id,
            "Панель организатора «ДОБРО.Коины».\n"
            "Выберите раздел кнопками ниже или введите /help для полного списка команд.",
            keyboard=ADMIN_KEYBOARD,
        )
        return True

    if cmd == "/forum_catalog":
        add_catalog(data)
        log_admin_action(data, from_id, "forum_catalog")
        save_data(data)
        _reply_admin(peer_id, "Каталог форума добавлен.")
        return True

    if cmd == "/backup":
        snap = create_snapshot(data, f"manual_event{data.get('event_number', 1)}")
        log_admin_action(data, from_id, "backup", snap.name)
        save_data(data)
        _reply_admin(peer_id, f"Резервная копия данных создана: {snap.name}")
        return True

    if cmd == "/export":
        kind = parts[1].lower() if len(parts) >= 2 else "participants"
        if kind in ("participants", "users", "участники"):
            out_path = export_participants_csv(data)
            summary = f"Отчёт по участникам (мероприятие #{data.get('event_number', 1)}, записей: {len(data['users'])})."
        elif kind in ("submissions", "заявки"):
            out_path = export_submissions_csv(data)
            summary = f"Отчёт по заявкам (всего записей: {len(data['submissions'])})."
        else:
            _reply_admin(peer_id, "Формат: /export или /export submissions")
            return True
        log_admin_action(data, from_id, "export", f"{kind} -> {out_path.name}")
        doc_ref = upload_doc_to_vk(peer_id, out_path, out_path.name)
        if doc_ref:
            _reply_admin(peer_id, summary, attachments=[doc_ref])
        else:
            _reply_admin(peer_id, f"{summary}\nФайл сохранён на сервере: {out_path}")
        return True

    if cmd == "/audit":
        limit = 20
        if len(parts) == 2:
            try:
                limit = max(1, min(50, int(parts[1])))
            except ValueError:
                _reply_admin(peer_id, "Формат: /audit [количество]")
                return True
        entries = data.get("audit_log", [])
        if not entries:
            _reply_admin(peer_id, "Журнал действий организаторов пока пуст.")
            return True
        lines = [f"Последние действия организаторов ({min(limit, len(entries))} из {len(entries)}):"]
        for e in entries[-limit:]:
            det = f" — {e['details']}" if e.get("details") else ""
            lines.append(f"• [{e['at']}] ID {e['admin_id']}: {e['action']}{det}")
        _reply_admin(peer_id, "\n".join(lines))
        return True

    if cmd == "/clear_catalog":
        if len(parts) == 2 and parts[1].lower() == "confirm":
            snap = create_snapshot(data, "before_clear_catalog")
            data["activities"] = []
            data["souvenirs"] = []
            log_admin_action(data, from_id, "clear_catalog", f"backup={snap.name}")
            save_data(data)
            _reply_admin(
                peer_id,
                f"Каталог заданий и сувениров очищен. Резервная копия: {snap.name}.\n"
                "Можно наполнять программу для нового мероприятия.",
            )
        else:
            _reply_admin(
                peer_id,
                "Это удалит все задания организатора и сувениры из списка (предварительно сохранив бэкап).\n"
                "Для подтверждения введите: /clear_catalog confirm",
            )
        return True

    if cmd == "/results":
        if len(parts) != 2 or not parts[1].isdigit():
            _reply_admin(peer_id, "Формат: /results <vk_id>")
            return True
        target = data["users"].get(parts[1])
        if target:
            target = ensure_user(data, int(parts[1]))
            _reply_admin(
                peer_id,
                f"{user_admin_ref(target['user_id'], target['name'])}, баланс {target['balance']}.\n"
                + result_history(data, target),
            )
        else:
            _reply_admin(peer_id, "Участник с таким VK ID пока не зарегистрирован.")
        return True

    if cmd == "/top":
        limit = 20
        if len(parts) == 2:
            try:
                limit = max(1, min(100, int(parts[1])))
            except ValueError:
                _reply_admin(peer_id, "Формат: /top [количество]")
                return True
        elif len(parts) > 2:
            _reply_admin(peer_id, "Формат: /top [количество]")
            return True
        _reply_admin(peer_id, format_leaderboard(data, limit=limit))
        return True

    if cmd == "/broadcast":
        if len(parts) < 2:
            _reply_admin(peer_id, "Формат: /broadcast <текст объявления>")
            return True
        body = text.split(None, 1)[1].strip()
        if not body:
            _reply_admin(peer_id, "Формат: /broadcast <текст объявления>")
            return True
        sent = 0
        for u in data["users"].values():
            uid = u.get("user_id")
            if uid and uid != from_id:
                send_message(uid, f"Объявление от организаторов:\n{body}", keyboard=None)
                sent += 1
        log_admin_action(data, from_id, "broadcast", f"recipients={sent}")
        _reply_admin(peer_id, f"Объявление поставлено в отправку участникам: {sent}.")
        return True

    if cmd == "/proof":
        if len(parts) != 2:
            _reply_admin(peer_id, "Формат: /proof <id_заявки>")
            return True
        sub = next((s for s in data["submissions"] if str(s["id"]) == parts[1]), None)
        if sub:
            refs = sub.get("attachments", [])
            urls = sub.get("attachment_urls", [])
            cost_str = f" ({sub['cost']} коинов)" if sub.get("cost") is not None else ""
            when_str = f"\nВремя подачи: {sub['created_at']}" if sub.get("created_at") else ""
            message = (
                f"Заявка #{sub['id']} [{sub['status']}] от {user_admin_ref(sub['user_id'], sub['user_name'])}.{when_str}\n"
                f"Задание: «{sub['activity']}»{cost_str}\n"
                f"Комментарий: {sub['comment'] or '—'}"
            )
            if urls:
                message += "\nСсылки на материалы:\n" + "\n".join(urls[:10])
            if not refs and sub.get("attachments_count"):
                message += "\nДля этой старой заявки сохранилось только количество вложений."

            fwd: Optional[dict[str, Any]] = None
            src_peer = sub.get("source_peer_id")
            src_cmids = sub.get("source_cmids") or ([sub["source_cmid"]] if sub.get("source_cmid") else [])
            if src_peer and src_cmids:
                fwd = {"peer_id": src_peer, "conversation_message_ids": src_cmids[:10]}

            kb = None
            if sub["status"] == "на проверке":
                sid = sub["id"]
                kb = make_inline_keyboard([
                    [
                        (f"Принять #{sid}", "positive", {"admin_cmd": f"/review {sid} принято"}),
                        (f"Отклонить #{sid}", "negative", {"admin_reject": sid}),
                    ]
                ])
            send_message(peer_id, message, keyboard=kb, attachments=refs, forward=fwd)
        else:
            _reply_admin(peer_id, "Заявка не найдена.")
        return True

    if cmd == "/help":
        _reply_admin(
            peer_id,
            "Команды организатора (/admin — панель с кнопками):\n\n"
            "Задания и сувениры:\n"
            "/add_act <баллы> <название> [| <инструкция> [| <лимит>]] — добавить задание (лимит: 0/много, 1, N)\n"
            "/edit_act <номер> <баллы> <название> [| <инструкция> [| <лимит>]] — изменить задание\n"
            "/del_act <номер> — удалить задание\n"
            "/add_souvenir <баллы> <название> — добавить сувенир\n"
            "/edit_souvenir <номер> <баллы> <название> — изменить сувенир\n"
            "/del_souvenir <номер> — удалить сувенир\n"
            "/forum_catalog — добавить каталог форума\n"
            "/clear_catalog confirm — очистить каталог под новое мероприятие\n\n"
            "Встроенные активности (викторины, опросы, фотокроссы):\n"
            "/builtins — список встроенных активностей\n"
            "/new_quiz — создать викторину\n"
            "/new_poll — создать опрос\n"
            "/new_photocross — создать фотокросс\n"
            "/toggle_builtin <id> — вкл/выкл встроенную активность\n"
            "/del_builtin <id> — удалить встроенную активность\n"
            "/builtin_results <id> — результаты викторины/опроса/фотокросса\n\n"
            "Модерация и вопросы:\n"
            "/submissions — список заявок на проверке\n"
            "/proof <id> — показать подтверждение заявки\n"
            "/review <id> <принято|не_принято> [комментарий] — модерация заявки\n"
            "/questions [all] — открытые (или все) вопросы участников\n"
            "/answer <id> <ответ> — ответить на вопрос участника\n\n"
            "Аукцион, отчёты и мероприятие:\n"
            "/auction_start <номер_сувенира> [шаг] — запустить аукцион по сувениру\n"
            "/auction_start custom <мин_ставка> <шаг> <название> — запустить произвольный лот\n"
            "/auction_status — статус аукциона и история лотов\n"
            "/auction_finish — завершить лот и списать коины у победителя\n"
            "/auction_cancel — отменить текущий лот без списания\n"
            "/top [N] — рейтинг участников по балансу\n"
            "/results <vk_id> — баланс и результаты участника\n"
            "/coins <+баллы|-баллы> <vk_id> <причина> — начислить/списать коины\n"
            "/export [submissions] — выгрузка отчёта в CSV (для Excel)\n"
            "/audit [N] — журнал действий организаторов\n"
            "/backup — создать резервную копию данных\n"
            "/broadcast <текст> — рассылка объявления участникам\n"
            "/reset_coins confirm — обнулить балансы после мероприятия",
        )
        return True

    if cmd == "/add_act":
        try:
            if len(parts) < 3:
                raise ValueError()
            cost = int(parts[1])
            tail = text.split(None, 2)[2].strip()
            name, instructions, limit, has_instr, _ = _parse_act_tail(tail)
            if cost < 0 or not name or any(a["name"] == name for a in data["activities"]):
                raise ValueError()
            act: dict[str, Any] = {"name": name, "cost": cost, "max_per_event": limit}
            if has_instr and instructions:
                act["instructions"] = instructions
            data["activities"].append(act)
            log_admin_action(data, from_id, "add_act", f"{name} ({cost})")
            save_data(data)
            _reply_admin(
                peer_id,
                f"Добавлена активность: «{name}» — {cost} коинов ({activity_limit_label(act)}).",
            )
        except ValueError:
            _reply_admin(
                peer_id,
                "Формат: /add_act <баллы> <название> [| <инструкция> [| <лимит: 0/много/1/N>]]",
            )
        return True

    if cmd == "/edit_act":
        try:
            if len(parts) < 4:
                raise ValueError()
            idx = int(parts[1]) - 1
            cost = int(parts[2])
            if idx < 0 or idx >= len(data["activities"]) or cost < 0:
                raise ValueError()
            tail = text.split(None, 3)[3].strip()
            name, instructions, limit, has_instr, has_limit = _parse_act_tail(tail)
            if not name:
                raise ValueError()
            if any(i != idx and a["name"] == name for i, a in enumerate(data["activities"])):
                raise ValueError()
            act = data["activities"][idx]
            act["name"] = name
            act["cost"] = cost
            if has_instr:
                if instructions:
                    act["instructions"] = instructions
                else:
                    act.pop("instructions", None)
            if has_limit:
                act["max_per_event"] = limit
            log_admin_action(data, from_id, "edit_act", f"#{idx + 1} {name} ({cost})")
            save_data(data)
            _reply_admin(
                peer_id,
                f"Активность #{idx + 1} обновлена: «{name}» — {cost} коинов ({activity_limit_label(act)}).",
            )
        except ValueError:
            _reply_admin(
                peer_id,
                "Формат: /edit_act <номер> <баллы> <название> [| <инструкция> [| <лимит>]]",
            )
        return True

    if cmd == "/del_act":
        try:
            if len(parts) != 2:
                raise ValueError()
            idx = int(parts[1]) - 1
            if idx < 0 or idx >= len(data["activities"]):
                raise ValueError()
            removed = data["activities"].pop(idx)
            log_admin_action(data, from_id, "del_act", removed["name"])
            save_data(data)
            _reply_admin(peer_id, f"Удалена активность: «{removed['name']}».")
        except ValueError:
            _reply_admin(peer_id, "Формат: /del_act <номер_из_списка>")
        return True

    if cmd == "/add_souvenir":
        try:
            if len(parts) < 3:
                raise ValueError()
            cost = int(parts[1])
            title = " ".join(parts[2:]).strip()
            if cost < 0 or not title:
                raise ValueError()
            data["souvenirs"].append({"title": title, "cost": cost})
            log_admin_action(data, from_id, "add_souvenir", f"{title} ({cost})")
            save_data(data)
            _reply_admin(peer_id, f"Добавлен сувенир: «{title}» — {cost} коинов.")
        except ValueError:
            _reply_admin(peer_id, "Формат: /add_souvenir 150 Футболка")
        return True

    if cmd == "/edit_souvenir":
        try:
            if len(parts) < 4:
                raise ValueError()
            idx = int(parts[1]) - 1
            cost = int(parts[2])
            title = " ".join(parts[3:]).strip()
            if idx < 0 or idx >= len(data["souvenirs"]) or cost < 0 or not title:
                raise ValueError()
            data["souvenirs"][idx]["title"] = title
            data["souvenirs"][idx]["cost"] = cost
            log_admin_action(data, from_id, "edit_souvenir", f"#{idx + 1} {title} ({cost})")
            save_data(data)
            _reply_admin(peer_id, f"Сувенир #{idx + 1} обновлён: «{title}» — от {cost} коинов.")
        except ValueError:
            _reply_admin(peer_id, "Формат: /edit_souvenir <номер> <баллы> <название>")
        return True

    if cmd == "/del_souvenir":
        try:
            if len(parts) != 2:
                raise ValueError()
            idx = int(parts[1]) - 1
            if idx < 0 or idx >= len(data["souvenirs"]):
                raise ValueError()
            removed = data["souvenirs"].pop(idx)
            log_admin_action(data, from_id, "del_souvenir", removed["title"])
            save_data(data)
            _reply_admin(peer_id, f"Удалён сувенир: «{removed['title']}».")
        except ValueError:
            _reply_admin(peer_id, "Формат: /del_souvenir <номер_из_списка>")
        return True

    # Встроенные активности
    if cmd == "/builtins":
        _reply_admin(peer_id, format_builtins_list(data))
        return True

    if cmd == "/new_quiz":
        start_builtin_wizard(data, peer_id, from_id, "quiz")
        return True

    if cmd == "/new_poll":
        start_builtin_wizard(data, peer_id, from_id, "poll")
        return True

    if cmd == "/new_photocross":
        start_builtin_wizard(data, peer_id, from_id, "photocross")
        return True

    if cmd == "/toggle_builtin":
        try:
            if len(parts) != 2:
                raise ValueError()
            bid = int(parts[1])
        except ValueError:
            _reply_admin(peer_id, "Формат: /toggle_builtin <id>")
            return True
        item = find_builtin(data, bid)
        if not item:
            _reply_admin(peer_id, f"Встроенная активность #{bid} не найдена.")
            return True
        item["enabled"] = not item.get("enabled", True)
        state_word = "включена" if item["enabled"] else "выключена"
        log_admin_action(data, from_id, "toggle_builtin", f"#{bid} -> {state_word}")
        save_data(data)
        _reply_admin(peer_id, f"Активность #{bid} «{item['title']}» {state_word}.")
        return True

    if cmd == "/del_builtin":
        try:
            if len(parts) != 2:
                raise ValueError()
            bid = int(parts[1])
        except ValueError:
            _reply_admin(peer_id, "Формат: /del_builtin <id>")
            return True
        items = data.get("builtin_activities", [])
        idx = next((i for i, b in enumerate(items) if b["id"] == bid), None)
        if idx is None:
            _reply_admin(peer_id, f"Встроенная активность #{bid} не найдена.")
            return True
        removed = items.pop(idx)
        log_admin_action(data, from_id, "del_builtin", f"#{bid} {removed['title']}")
        save_data(data)
        label = KIND_LABELS.get(removed["kind"], removed["kind"])
        _reply_admin(peer_id, f"Удалена встроенная активность #{bid} [{label}] «{removed['title']}».")
        return True

    if cmd == "/builtin_results":
        try:
            if len(parts) != 2:
                raise ValueError()
            bid = int(parts[1])
        except ValueError:
            _reply_admin(peer_id, "Формат: /builtin_results <id>")
            return True
        _reply_admin(peer_id, format_builtin_results(data, bid))
        return True

    # Аукцион
    if cmd == "/auction_start":
        if len(parts) >= 5 and parts[1].lower() == "custom":
            try:
                start_price = int(parts[2])
                min_step = int(parts[3])
                title = " ".join(parts[4:]).strip()
                if start_price < 0 or min_step <= 0 or not title:
                    raise ValueError()
            except ValueError:
                _reply_admin(peer_id, "Формат: /auction_start custom <мин_ставка> <шаг> <название>")
                return True
            if start_auction(data, peer_id, title, start_price, min_step=min_step):
                log_admin_action(data, from_id, "auction_start", f"{title} ({start_price}, step={min_step})")
            return True
        if len(parts) in (2, 3):
            try:
                idx = int(parts[1]) - 1
                min_step = int(parts[2]) if len(parts) == 3 else 10
                if idx < 0 or idx >= len(data["souvenirs"]) or min_step <= 0:
                    raise ValueError()
            except ValueError:
                _reply_admin(
                    peer_id,
                    "Формат: /auction_start <номер_сувенира> [шаг]\n"
                    "Или: /auction_start custom <мин_ставка> <шаг> <название>",
                )
                return True
            souvenir = data["souvenirs"][idx]
            if start_auction(data, peer_id, souvenir["title"], int(souvenir["cost"]), min_step=min_step, souvenir_index=idx):
                log_admin_action(data, from_id, "auction_start", f"{souvenir['title']} ({souvenir['cost']}, step={min_step})")
            return True
        _reply_admin(
            peer_id,
            "Формат: /auction_start <номер_сувенира> [шаг]\n"
            "Или: /auction_start custom <мин_ставка> <шаг> <название>",
        )
        return True

    if cmd == "/auction_status":
        _reply_admin(peer_id, format_auction_status(data))
        return True

    if cmd == "/auction_finish":
        lot = data.get("auction")
        lot_title = lot["title"] if lot else ""
        finish_auction(data, peer_id)
        if lot and data.get("auction") is None:
            log_admin_action(data, from_id, "auction_finish", lot_title)
        return True

    if cmd == "/auction_cancel":
        lot = data.get("auction")
        if cancel_auction(data, peer_id) and lot:
            log_admin_action(data, from_id, "auction_cancel", lot["title"])
        return True

    if cmd == "/coins":
        try:
            if len(parts) < 3:
                raise ValueError()
            delta = int(parts[1])
            target_id = int(parts[2])
            if delta == 0 or target_id <= 0:
                raise ValueError()
            reason = " ".join(parts[3:]).strip() or "Корректировка организатором"
            ok, new_bal = change_coins(
                data,
                target_id,
                delta,
                reason=reason,
                record_completed=True,
                allow_negative=False,
            )
            if ok:
                log_admin_action(data, from_id, "coins", f"user={target_id} {delta:+d} ({reason})")
                _reply_admin(peer_id, f"Баланс участника {target_id}: {new_bal} коинов.")
                send_message(
                    target_id,
                    f"Изменение баланса ({delta:+d} ДОБРО.Коинов). Причина: {reason}. Текущий баланс: {new_bal}.",
                    keyboard=None,
                )
            else:
                _reply_admin(
                    peer_id,
                    f"Недостаточно коинов у участника {target_id}: текущий баланс {new_bal}, нельзя списать {-delta}.",
                )
        except ValueError:
            _reply_admin(peer_id, "Формат: /coins <+баллы|-баллы> <vk_id> [Причина] (ненулевое изменение, положительный VK ID)")
        return True

    if cmd == "/submissions":
        pending = [s for s in data["submissions"] if s["status"] == "на проверке"]
        if not pending:
            _reply_admin(peer_id, "Заявок на проверке нет.")
        else:
            lines = ["Заявки на проверке:"]
            for s in pending:
                when = f" [{s['created_at']}]" if s.get("created_at") else ""
                lines.append(
                    f"#{s['id']}{when} | {s['user_name']} (ID {s['user_id']}) | "
                    f"«{s['activity']}» | вложений: {s['attachments_count']} | "
                    f"комментарий: {s['comment'] or '—'}"
                )
            lines.append("\nПосмотреть: /proof <id> · Проверить: /review <id> принято|не_принято [комментарий]")
            _reply_admin(peer_id, "\n".join(lines))
        return True

    if cmd == "/review":
        try:
            if len(parts) < 3:
                raise ValueError()
            sub_id = int(parts[1])
            verdict = parts[2].lower()
            if verdict not in ("принято", "не_принято"):
                raise ValueError()
            review_comment = text.split(None, 3)[3].strip() if len(parts) >= 4 else ""
            _apply_review(data, peer_id, from_id, sub_id, verdict, review_comment)
        except ValueError:
            _reply_admin(peer_id, "Формат: /review <id_заявки> <принято|не_принято> [комментарий]")
        return True

    if cmd == "/questions":
        show_all = len(parts) >= 2 and parts[1].lower() in ("all", "все")
        if show_all:
            items = data["questions"][-20:]
            header = "Все вопросы участников (последние 20):"
        else:
            items = [q for q in data["questions"] if q.get("status", "открыт") != "отвечен"]
            header = "Открытые вопросы участников:"
        if not items:
            if show_all:
                _reply_admin(peer_id, "Вопросов от участников нет.")
            else:
                _reply_admin(peer_id, "Открытых вопросов нет. Посмотреть историю: /questions all")
        else:
            lines = [header]
            for q in items:
                status = q.get("status", "открыт")
                when = f" ({q['created_at']})" if q.get("created_at") else ""
                att_count = len(q.get("attachments", []))
                att_str = f" | вложений: {att_count}" if att_count else ""
                line = f"#{q['id']} [{status}]{when} | {user_admin_ref(q['user_id'], q['user_name'])}{att_str}: {q['text']}"
                if q.get("answer"):
                    line += f"\n   Ответ: {q['answer']}"
                lines.append(line)
            lines.append("\nОтветить: /answer <id> <текст ответа>")
            _reply_admin(peer_id, "\n".join(lines))
        return True

    if cmd == "/answer":
        try:
            if len(parts) < 3:
                raise ValueError()
            q_id = int(parts[1])
            answer_text = text.split(None, 2)[2].strip()
            if not answer_text:
                raise ValueError()
        except ValueError:
            _reply_admin(peer_id, "Формат: /answer <id_вопроса> <текст ответа>")
            return True
        _apply_answer(data, peer_id, from_id, q_id, answer_text)
        return True

    if cmd == "/reset_coins":
        if len(parts) != 2 or parts[1].lower() != "confirm":
            users_count = len(data["users"])
            next_event = data.get("event_number", 1) + 1
            auction_note = "\nАктивный аукцион будет закрыт без списания." if data.get("auction") else ""
            send_message(
                peer_id,
                f"Внимание! Команда обнулит балансы всех участников ({users_count} чел.), "
                f"закроет неразобранные заявки и откроет мероприятие #{next_event} "
                f"(предварительно будет создана резервная копия).{auction_note}\n"
                "Для подтверждения нажмите кнопку ниже или введите: /reset_coins confirm",
                keyboard=make_keyboard([
                    [("Подтвердить обнуление", "negative", {"admin_cmd": "/reset_coins confirm"})],
                    ["Отмена"],
                ]),
            )
            return True
        cur_event = data.get("event_number", 1)
        snap = create_snapshot(data, f"before_reset_event{cur_event}")
        cancel_auction(data, None, reason="мероприятие завершено")
        data["event_number"] = cur_event + 1
        for u in data["users"].values():
            u["balance"] = 0
            u.update(state=None, draft={}, paused_modules={})
        for sub in data["submissions"]:
            if sub["status"] == "на проверке":
                sub["status"] = "мероприятие завершено"
        log_admin_action(data, from_id, "reset_coins", f"event {cur_event} -> {data['event_number']}, backup={snap.name}")
        save_data(data)
        _reply_admin(
            peer_id,
            f"Балансы всех участников обнулены. Открыто мероприятие #{data['event_number']}.\n"
            f"Резервная копия сохранена: {snap.name}",
        )
        return True

    _reply_admin(peer_id, f"Неизвестная команда организатора «{cmd}». Список команд: /help")
    return True
