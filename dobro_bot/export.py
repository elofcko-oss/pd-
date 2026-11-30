"""Экспорт отчётов программы «ДОБРО.Коины» в CSV (UTF-8 BOM, разделитель «;» для Excel)."""
import csv
from datetime import datetime
from pathlib import Path
from typing import Any

from . import storage


def _exports_dir() -> Path:
    export_dir = Path(storage.DATA_FILE).parent / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    return export_dir


def export_participants_csv(data: dict[str, Any]) -> Path:
    event = data.get("event_number", 1)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = _exports_dir() / f"dobro_participants_event{event}_{stamp}.csv"

    subs_by_user: dict[int, list[dict[str, Any]]] = {}
    for sub in data.get("submissions", []):
        subs_by_user.setdefault(int(sub["user_id"]), []).append(sub)

    ranked = sorted(
        data.get("users", {}).values(),
        key=lambda u: (-int(u.get("balance", 0)), u.get("name", "")),
    )

    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow([
            "Место",
            "VK ID",
            "ФИО / Ник",
            "Профиль VK",
            "Идентифицирован",
            "Баланс ДОБРО.Коинов",
            "Записей в истории",
            "Принято заявок",
            "Отклонено заявок",
            "На проверке",
            "Выиграно на аукционе",
            "Дата регистрации",
        ])
        for rank, u in enumerate(ranked, 1):
            uid = int(u["user_id"])
            user_subs = subs_by_user.get(uid, [])
            accepted = sum(1 for s in user_subs if s.get("status") == "принято")
            rejected = sum(1 for s in user_subs if s.get("status") == "не принято")
            pending = sum(1 for s in user_subs if s.get("status") == "на проверке")
            wins = sum(1 for c in u.get("completed", []) if c.get("status") == "выиграно")
            writer.writerow([
                rank,
                uid,
                u.get("name", ""),
                f"https://vk.com/id{uid}",
                "Да" if u.get("identified") else "Нет",
                int(u.get("balance", 0)),
                len(u.get("completed", [])),
                accepted,
                rejected,
                pending,
                wins,
                u.get("created_at", ""),
            ])
    return out_path


def export_submissions_csv(data: dict[str, Any]) -> Path:
    event = data.get("event_number", 1)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = _exports_dir() / f"dobro_submissions_event{event}_{stamp}.csv"

    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow([
            "ID заявки",
            "Мероприятие",
            "Дата подачи",
            "VK ID",
            "ФИО / Ник",
            "Профиль VK",
            "Задание",
            "Стоимость",
            "Статус",
            "Вложений",
            "Комментарий участника",
            "Комментарий организатора",
            "Дата проверки",
            "Ссылки на материалы",
        ])
        for s in data.get("submissions", []):
            uid = int(s["user_id"])
            writer.writerow([
                s.get("id", ""),
                s.get("event", 1),
                s.get("created_at", ""),
                uid,
                s.get("user_name", ""),
                f"https://vk.com/id{uid}",
                s.get("activity", ""),
                s.get("cost", ""),
                s.get("status", ""),
                s.get("attachments_count", 0),
                (s.get("comment") or "").replace("\n", " | "),
                s.get("review_comment", ""),
                s.get("reviewed_at", ""),
                " ".join(s.get("attachment_urls", [])),
            ])
    return out_path
