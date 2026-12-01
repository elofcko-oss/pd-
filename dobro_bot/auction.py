"""Аукцион сувениров и рейтинг участников по балансу ДОБРО.Коинов."""
from typing import Any, Optional

from .eco import pause_eco
from .storage import ensure_user, now_iso, save_data, set_user_state, user_admin_ref
from .vk import MAIN_KEYBOARD, make_keyboard, notify_admins, parse_payload, send_message


def min_next_bid(lot: dict[str, Any]) -> int:
    if lot.get("leader_id") is None:
        return int(lot["start_price"])
    return int(lot["current_bid"]) + int(lot["min_step"])


def auction_keyboard(lot: dict[str, Any]) -> dict[str, Any]:
    nxt = min_next_bid(lot)
    return make_keyboard([
        [
            (f"Ставка {nxt}", "positive", {"auction_bid": nxt, "lot_id": lot["id"]}),
            ("Своя ставка", "primary", {"auction_custom": True, "lot_id": lot["id"]}),
        ],
        [
            ("Обновить аукцион", "secondary", {"auction_refresh": True}),
            "Меню",
        ],
    ])


def format_lot_card(lot: dict[str, Any], user_balance: Optional[int] = None) -> str:
    nxt = min_next_bid(lot)
    lines = [
        f"Активный аукцион (лот #{lot['id']}): «{lot['title']}»",
        f"Стартовая цена: {lot['start_price']} коинов · шаг ставки: {lot['min_step']} коинов",
    ]
    if lot.get("leader_id"):
        lines.append(f"Текущая ставка: {lot['current_bid']} коинов (лидер: {lot['leader_name']})")
    else:
        lines.append("Ставок пока нет — можно сделать первую ставку.")
    lines.append(f"Минимальная следующая ставка: {nxt} коинов")
    if user_balance is not None:
        lines.append(f"Ваш баланс: {user_balance} ДОБРО.Коинов")
    return "\n".join(lines)


def show_souvenirs_and_auction(data: dict[str, Any], user: dict[str, Any], peer_id: int) -> None:
    lines: list[str] = []
    if not data["souvenirs"]:
        lines.append("Банк сувениров пока не заполнен. Обмен проходит в формате аукциона.")
    else:
        lines.append("Банк сувениров (обмен в формате аукциона):")
        for i, item in enumerate(data["souvenirs"], 1):
            lines.append(f"{i}. {item['title']} — от {item['cost']} коинов")

    is_dm = peer_id == user["user_id"]
    lot = data.get("auction")
    if lot and lot.get("status") == "active":
        lines.append("")
        lines.append(format_lot_card(lot, user["balance"]))
        kb = auction_keyboard(lot) if is_dm else None
        send_message(peer_id, "\n".join(lines), keyboard=kb)
    else:
        lines.append("\nАктивных торгов сейчас нет — следите за объявлениями организаторов.")
        send_message(peer_id, "\n".join(lines), keyboard=MAIN_KEYBOARD if is_dm else None)


def place_bid(data: dict[str, Any], user: dict[str, Any], peer_id: int, amount: int) -> None:
    uid = user["user_id"]
    is_dm = peer_id == uid
    lot = data.get("auction")
    if not lot or lot.get("status") != "active":
        if is_dm:
            set_user_state(data, uid, None, draft={})
        send_message(peer_id, "Сейчас нет активного аукциона.", keyboard=MAIN_KEYBOARD if is_dm else None)
        return

    kb = auction_keyboard(lot) if is_dm else None
    if lot.get("leader_id") == uid:
        if is_dm:
            set_user_state(data, uid, None, draft={})
        send_message(
            peer_id,
            f"Вы уже лидируете по лоту «{lot['title']}» со ставкой {lot['current_bid']} коинов.",
            keyboard=kb,
        )
        return

    needed = min_next_bid(lot)
    if amount < 0 or amount < needed:
        if is_dm:
            set_user_state(data, uid, None, draft={})
        send_message(
            peer_id,
            f"Ставка должна быть не меньше {needed} ДОБРО.Коинов (текущая: {lot['current_bid']}, шаг: {lot['min_step']}).",
            keyboard=kb,
        )
        return

    if user["balance"] < amount:
        if is_dm:
            set_user_state(data, uid, None, draft={})
        send_message(
            peer_id,
            f"Недостаточно ДОБРО.Коинов для ставки {amount}. Ваш баланс: {user['balance']} коинов.",
            keyboard=kb,
        )
        return

    prev_leader_id = lot.get("leader_id")
    lot["current_bid"] = amount
    lot["leader_id"] = uid
    lot["leader_name"] = user["name"]
    lot.setdefault("bids", []).append({
        "user_id": uid,
        "user_name": user["name"],
        "amount": amount,
        "created_at": now_iso(),
    })
    if is_dm:
        set_user_state(data, uid, None, draft={})
    save_data(data)

    send_message(
        peer_id,
        f"Ставка принята! Вы лидируете по лоту «{lot['title']}» со ставкой {amount} ДОБРО.Коинов.",
        keyboard=auction_keyboard(lot) if is_dm else None,
    )

    if prev_leader_id and prev_leader_id != uid:
        prev_user = data["users"].get(str(prev_leader_id), {})
        nxt = min_next_bid(lot)
        send_message(
            prev_leader_id,
            f"Вашу ставку по лоту «{lot['title']}» перебили!\n"
            f"Новая ставка: {amount} коинов (лидер: {user['name']}).\n"
            f"Чтобы вернуть лидерство, нужна ставка от {nxt} коинов.",
            keyboard=auction_keyboard(lot) if not prev_user.get("state") else None,
        )

    notify_admins(
        f"[Аукцион #{lot['id']}] Новая ставка: {amount} коинов — {user_admin_ref(uid, user['name'])} (лот «{lot['title']}»)."
    )


def start_auction(
    data: dict[str, Any],
    peer_id: int,
    title: str,
    start_price: int,
    min_step: int = 10,
    souvenir_index: Optional[int] = None,
) -> bool:
    if data.get("auction") and data["auction"].get("status") == "active":
        lot = data["auction"]
        send_message(
            peer_id,
            f"Уже идёт аукцион по лоту #{lot['id']} «{lot['title']}». "
            "Завершите его (/auction_finish) или отмените (/auction_cancel).",
            keyboard=None,
        )
        return False

    lot_id = data.get("next_lot_id", 1)
    data["next_lot_id"] = lot_id + 1
    lot = {
        "id": lot_id,
        "title": title,
        "souvenir_index": souvenir_index,
        "start_price": start_price,
        "min_step": min_step,
        "current_bid": 0,
        "leader_id": None,
        "leader_name": "",
        "bids": [],
        "event": data.get("event_number", 1),
        "status": "active",
        "created_at": now_iso(),
    }
    data["auction"] = lot
    save_data(data)

    kb = auction_keyboard(lot)
    announcement = (
        f"Старт аукциона! Лот #{lot_id}: «{title}»\n"
        f"Стартовая цена: {start_price} ДОБРО.Коинов · шаг ставки: {min_step} коинов.\n"
        "Сделайте ставку кнопкой ниже или в разделе «Сувениры / Аукцион»!"
    )
    notified = 0
    for u in data["users"].values():
        uid = u.get("user_id")
        if uid and uid != peer_id:
            send_message(uid, announcement, keyboard=kb if not u.get("state") else None)
            notified += 1

    send_message(
        peer_id,
        f"Аукцион по лоту #{lot_id} «{title}» запущен!\n"
        f"Стартовая цена: {start_price} коинов, шаг: {min_step}. Уведомлено участников: {notified}.\n"
        "Управление: /auction_status, /auction_finish, /auction_cancel",
        keyboard=None,
    )
    return True


def finish_auction(data: dict[str, Any], peer_id: int) -> None:
    lot = data.get("auction")
    if not lot or lot.get("status") != "active":
        send_message(peer_id, "Активного аукциона сейчас нет.", keyboard=None)
        return

    leader_id = lot.get("leader_id")
    if not leader_id:
        lot["status"] = "без ставок"
        lot["finished_at"] = now_iso()
        data.setdefault("auction_history", []).append(lot)
        data["auction"] = None
        save_data(data)
        send_message(peer_id, f"Аукцион по лоту #{lot['id']} «{lot['title']}» завершён без ставок.", keyboard=None)
        return

    leader = ensure_user(data, leader_id)
    winning_bid = int(lot["current_bid"])
    if leader["balance"] < winning_bid:
        send_message(
            peer_id,
            f"Не удалось завершить лот автоматически: у лидера {user_admin_ref(leader_id, leader['name'])} "
            f"баланс ({leader['balance']}) меньше ставки ({winning_bid}). "
            "Проверьте баланс (/results) или отмените лот (/auction_cancel).",
            keyboard=None,
        )
        return

    event = data.get("event_number", 1)
    leader["balance"] -= winning_bid
    leader["completed"].append({
        "activity": f"Аукцион: {lot['title']}",
        "coins": -winning_bid,
        "status": "выиграно",
        "event": event,
        "created_at": now_iso(),
    })
    lot["status"] = "завершён"
    lot["finished_at"] = now_iso()
    data.setdefault("auction_history", []).append(lot)
    data["auction"] = None
    save_data(data)

    if leader.get("state") == "waiting_auction_bid":
        set_user_state(data, leader_id, None, draft={})
        leader_kb = MAIN_KEYBOARD
    else:
        leader_kb = MAIN_KEYBOARD if not leader.get("state") else None
    send_message(
        leader_id,
        f"Поздравляем! Вы выиграли аукцион по лоту «{lot['title']}» за {winning_bid} ДОБРО.Коинов!\n"
        f"Списано {winning_bid} коинов. Ваш остаток: {leader['balance']} ДОБРО.Коинов.\n"
        "Обратитесь к организаторам для получения сувенира.",
        keyboard=leader_kb,
    )

    other_bidders = {b["user_id"] for b in lot.get("bids", []) if b["user_id"] != leader_id}
    for uid in other_bidders:
        u = data["users"].get(str(uid), {})
        if u.get("state") == "waiting_auction_bid":
            set_user_state(data, uid, None, draft={})
            ukb = MAIN_KEYBOARD
        else:
            ukb = MAIN_KEYBOARD if not u.get("state") else None
        send_message(
            uid,
            f"Аукцион по лоту «{lot['title']}» завершён. Победитель: {leader['name']} ({winning_bid} коинов).",
            keyboard=ukb,
        )

    send_message(
        peer_id,
        f"Лот #{lot['id']} «{lot['title']}» завершён!\n"
        f"Победитель: {user_admin_ref(leader_id, leader['name'])}\n"
        f"Выигрышная ставка: {winning_bid} коинов (списано автоматически, остаток: {leader['balance']}).",
        keyboard=None,
    )


def cancel_auction(data: dict[str, Any], peer_id: Optional[int], reason: str = "отменён") -> bool:
    lot = data.get("auction")
    if not lot or lot.get("status") != "active":
        if peer_id is not None:
            send_message(peer_id, "Активного аукциона сейчас нет.", keyboard=None)
        return False

    lot["status"] = reason
    lot["finished_at"] = now_iso()
    data.setdefault("auction_history", []).append(lot)
    data["auction"] = None
    save_data(data)

    bidders = {b["user_id"] for b in lot.get("bids", [])}
    for uid in bidders:
        u = data["users"].get(str(uid), {})
        if u.get("state") == "waiting_auction_bid":
            set_user_state(data, uid, None, draft={})
            ukb = MAIN_KEYBOARD
        else:
            ukb = MAIN_KEYBOARD if not u.get("state") else None
        send_message(
            uid,
            f"Аукцион по лоту «{lot['title']}» закрыт ({reason}). ДОБРО.Коины не списывались.",
            keyboard=ukb,
        )

    if peer_id is not None:
        send_message(peer_id, f"Аукцион по лоту #{lot['id']} «{lot['title']}» отменён ({reason}).", keyboard=None)
    return True


def format_auction_status(data: dict[str, Any]) -> str:
    lot = data.get("auction")
    lines: list[str] = []
    if lot and lot.get("status") == "active":
        lines.append(format_lot_card(lot))
        if lot.get("leader_id"):
            lines.append(f"Профиль лидера: https://vk.com/id{lot['leader_id']}")
        bids = lot.get("bids", [])
        if bids:
            lines.append("\nПоследние ставки:")
            for b in bids[-10:]:
                lines.append(f"• {b['amount']} коинов — {b['user_name']} (ID {b['user_id']})")
        lines.append("\nЗавершить: /auction_finish · Отменить: /auction_cancel")
    else:
        lines.append("Сейчас активного аукциона нет.")
        lines.append("Запустить: /auction_start <номер_сувенира> [шаг]")

    history = data.get("auction_history", [])
    if history:
        lines.append("\nПоследние завершённые лоты:")
        for h in history[-5:]:
            winner = f"{h['leader_name']} (ID {h['leader_id']}) — {h['current_bid']} к." if h.get("leader_id") else "без ставок"
            lines.append(f"• Лот #{h['id']} «{h['title']}» [{h['status']}]: {winner}")
    return "\n".join(lines)


def format_leaderboard(data: dict[str, Any], limit: int = 20) -> str:
    users = list(data.get("users", {}).values())
    if not users:
        return "Зарегистрированных участников пока нет."
    ranked = sorted(users, key=lambda u: (-int(u.get("balance", 0)), u.get("name", "")))
    total_coins = sum(max(0, int(u.get("balance", 0))) for u in users)
    lines = [
        f"Рейтинг участников (всего: {len(users)}, коинов в обороте: {total_coins}):"
    ]
    for i, u in enumerate(ranked[:limit], 1):
        uid = u.get("user_id")
        lines.append(f"{i}. {u.get('name', f'Участник #{uid}')} (ID {uid}, vk.com/id{uid}) — {u.get('balance', 0)} коинов")
    return "\n".join(lines)


def handle_auction(data: dict[str, Any], user: dict[str, Any], msg: dict[str, Any]) -> bool:
    peer_id = msg["peer_id"]
    from_id = msg["from_id"]
    text = msg.get("text", "").strip()
    payload = parse_payload(msg.get("payload"))
    state = user.get("state")

    if payload.get("auction_refresh") or (text == "Обновить аукцион" and state in (None, "waiting_auction_bid")):
        if peer_id == from_id:
            pause_eco(user)
            if state == "waiting_auction_bid":
                set_user_state(data, from_id, None, draft={})
        show_souvenirs_and_auction(data, user, peer_id)
        return True

    if "auction_bid" in payload:
        if peer_id == from_id:
            pause_eco(user)
        lot = data.get("auction")
        if not lot or lot.get("status") != "active" or payload.get("lot_id") != lot["id"]:
            if peer_id == from_id:
                set_user_state(data, from_id, None, draft={})
            send_message(
                peer_id,
                "Этот лот уже завершён. Откройте «Сувениры / Аукцион» для актуального статуса.",
                keyboard=MAIN_KEYBOARD if peer_id == from_id else None,
            )
            return True
        try:
            amount = int(payload["auction_bid"])
        except (TypeError, ValueError):
            return False
        place_bid(data, user, peer_id, amount)
        return True

    if payload.get("auction_custom") or (text == "Своя ставка" and state in (None, "waiting_auction_bid")):
        pause_eco(user)
        lot = data.get("auction")
        if not lot or lot.get("status") != "active":
            set_user_state(data, from_id, None, draft={})
            send_message(peer_id, "Сейчас нет активного аукциона.", keyboard=MAIN_KEYBOARD)
            return True
        if payload.get("lot_id") and payload["lot_id"] != lot["id"]:
            set_user_state(data, from_id, None, draft={})
            send_message(peer_id, "Этот лот уже завершён. Откройте «Сувениры / Аукцион».", keyboard=MAIN_KEYBOARD)
            return True
        nxt = min_next_bid(lot)
        set_user_state(data, from_id, "waiting_auction_bid", draft={"lot_id": lot["id"]})
        send_message(
            peer_id,
            f"Введите вашу ставку числом (не меньше {nxt} коинов, ваш баланс: {user['balance']}) или «Отмена»:",
            keyboard=make_keyboard([["Отмена", "Меню"]]),
        )
        return True

    if state == "waiting_auction_bid":
        lot = data.get("auction")
        if not lot or lot.get("status") != "active" or user.get("draft", {}).get("lot_id") != lot["id"]:
            set_user_state(data, from_id, None, draft={})
            send_message(peer_id, "Лот уже закрыт.", keyboard=MAIN_KEYBOARD)
            return True
        try:
            amount = int(text)
        except ValueError:
            send_message(peer_id, "Введите целое число ДОБРО.Коинов или «Отмена».", keyboard=make_keyboard([["Отмена", "Меню"]]))
            return True
        place_bid(data, user, peer_id, amount)
        return True

    return False
