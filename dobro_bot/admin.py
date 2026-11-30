from typing import Any

from .config import ADMIN_IDS
from .forum import add_catalog
from .storage import ensure_user, result_history, change_coins, record_activity_result, save_data
from .vk import send_message


def handle_admin_command(data: dict[str, Any], peer_id: int, from_id: int, text: str) -> bool:
    if from_id not in ADMIN_IDS or not text.startswith("/"):
        return False

    parts = text.split()
    cmd = parts[0].lower()

    if peer_id != from_id:
        send_message(peer_id, "Команды организатора доступны в личных сообщениях сообщества.")
        return True

    if cmd == "/forum_catalog":
        add_catalog(data)
        save_data(data)
        send_message(peer_id, "Каталог форума добавлен.")
        return True

    if cmd == "/results" and len(parts) == 2:
        user = data["users"].get(parts[1])
        if user:
            user = ensure_user(data, int(parts[1]))
            send_message(peer_id, f"{user['name']} (VK ID {parts[1]}), баланс {user['balance']}.\n" + result_history(data, user))
        else:
            send_message(peer_id, "Участник с таким VK ID пока не зарегистрирован.")
        return True

    if cmd == "/proof" and len(parts) == 2:
        sub = next((s for s in data["submissions"] if str(s["id"]) == parts[1]), None)
        if sub:
            refs = sub.get("attachments", [])
            message = f"Заявка #{sub['id']} от {sub['user_name']} (ID {sub['user_id']}).\n{sub['activity']}\n{sub['comment']}"
            if not refs and sub.get("attachments_count"):
                message += "\nДля этой старой заявки сохранилось только количество вложений."
            send_message(peer_id, message, attachments=refs)
        else:
            send_message(peer_id, "Заявка не найдена.")
        return True

    if cmd == "/help":
        send_message(
            peer_id,
            "Команды организатора:\n"
            "/add_act <баллы> <название> — добавить активность\n"
            "/del_act <номер> — удалить активность\n"
            "/add_souvenir <баллы> <название> — добавить сувенир\n"
            "/coins <+баллы|-баллы> <vk_id> <причина> — начислить/списать коины\n"
            "/forum_catalog — добавить задания и подарки форума\n"
            "/results <vk_id> — баланс и результаты участника\n"
            "/proof <id> — показать подтверждение заявки\n"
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
            if cost < 0 or not name or any(a["name"] == name for a in data["activities"]):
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
            if cost < 0 or not title:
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

            if sub["status"] != "на проверке":
                send_message(peer_id, f"Заявка #{sub_id} уже обработана.")
                return True

            if verdict == "принято":
                act = next((a for a in data["activities"] if a["name"] == sub["activity"]), None)
                reward = sub.get("cost")
                if reward is None:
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
        data["event_number"] = data.get("event_number", 1) + 1
        for u in data["users"].values():
            u["balance"] = 0
            u.update(state=None, draft={}, paused_modules={})
        for sub in data["submissions"]:
            if sub["status"] == "на проверке":
                sub["status"] = "мероприятие завершено"
        save_data(data)
        send_message(peer_id, "Балансы всех участников обнулены.")
        return True

    return False
