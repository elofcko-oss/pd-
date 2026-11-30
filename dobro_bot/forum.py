"""Каталог форума «Сурские ласточки» 2026 и правила подачи результатов."""

from typing import Any, Optional

ACTIVITIES = (
    ("Заявка на меру поддержки на ДОБРО.РФ", 20, "Прикрепи скриншот поданной заявки.", None),
    ("Активное участие на лекции", 50, "Укажи лекцию и свой вопрос или предложение спикеру.", None),
    ("Мем про форум", 30, "Пришли свой мем про форум.", None),
    ("Онлайн-курс на ДОБРО.РФ", 100, "Пришли электронный сертификат. Дата прохождения должна совпадать с датами форума. Засчитывается один раз за форум.", 1),
    ("Пост о форуме во ВКонтакте", 200, "Пришли ссылку на пост с хештегами #СурскиеЛасточки2026 #Молодежь58 #ТвойПолетУспеха.", None),
    ("Статья в ДОБРО.МЕДИА", 300, "Пришли ссылку на статью о добром деле или форуме на ДОБРО.РФ.", None),
    ("Видео о форуме", 500, "Пришли видео, клип или ссылку на ролик о форуме.", None),
    ("Конкурс молодёжных проектов «Копилка идей»", 1000, "Пришли подтверждение участия в региональном конкурсе.", None),
    ("Гонка героев", 1500, "Пришли подтверждение участия в гонке.", None),
)
COURSE = "Онлайн-курс на ДОБРО.РФ"

SOUVENIRS = (
    ("Два стикерпака добровольца и шопер", 500),
    ("Кепка «Сурский край» и брелок «Молодёжь58»", 700),
    ("Термос «Сурские ласточки»", 900),
    ("Мерч Добра: футболка, шопер, блокнот, ручка и брелок", 1000),
    ("Бомбер с шевронами", 1200),
    ("Power bank «Сурский край»", 1400),
    ("Толстовка «Пенза»", 1500),
    ("Bluetooth-колонка", 2000),
)


def add_catalog(data):
    activities = data["activities"]
    for name, cost, instructions, max_per_event in ACTIVITIES:
        if not any(a["name"] == name for a in activities):
            activities.append({
                "name": name,
                "cost": cost,
                "instructions": instructions,
                "max_per_event": max_per_event,
            })
    for title, cost in SOUVENIRS:
        if not any(s["title"] == title for s in data["souvenirs"]):
            data["souvenirs"].append({"title": title, "cost": cost})


def activity_limit(activity: dict[str, Any]) -> Optional[int]:
    if "max_per_event" in activity:
        val = activity["max_per_event"]
        return int(val) if val and int(val) > 0 else None
    if activity.get("name") == COURSE:
        return 1
    return None


def activity_limit_label(activity: dict[str, Any]) -> str:
    limit = activity_limit(activity)
    if limit is None:
        return "можно выполнять несколько раз"
    if limit == 1:
        return "1 раз за мероприятие"
    return f"до {limit} раз за мероприятие"


def activity_attempts_used(data: dict[str, Any], uid: int, activity_name: str) -> int:
    event = data.get("event_number", 1)
    return sum(
        1
        for s in data["submissions"]
        if s["user_id"] == uid
        and s["activity"] == activity_name
        and s.get("event", 1) == event
        and s["status"] in ("на проверке", "принято")
    )


def can_submit_activity(data: dict[str, Any], uid: int, activity: dict[str, Any]) -> tuple[bool, str]:
    limit = activity_limit(activity)
    if limit is None:
        return True, ""
    used = activity_attempts_used(data, uid, activity["name"])
    if used >= limit:
        if limit == 1:
            return False, f"Задание «{activity['name']}» можно выполнить только 1 раз за мероприятие (заявка уже принята или на проверке)."
        return False, f"По заданию «{activity['name']}» достигнут лимит ({limit} раз за мероприятие)."
    return True, ""


def course_claimed(data, uid):
    return activity_attempts_used(data, uid, COURSE) >= 1


def _collect_attachments(items: list[dict[str, Any]], refs: list[str], seen: set[str]) -> None:
    for item in items or ():
        kind = item.get("type")
        if kind not in ("photo", "video", "doc", "wall"):
            continue
        media = item.get(kind) or {}
        owner_id = media.get("owner_id")
        if owner_id is None and kind == "wall":
            owner_id = media.get("from_id")
        media_id = media.get("id")
        if owner_id is None or media_id is None:
            continue
        ref = f"{kind}{owner_id}_{media_id}"
        if media.get("access_key"):
            ref += "_" + str(media["access_key"])
        if ref not in seen:
            seen.add(ref)
            refs.append(ref)


def _walk_nested_messages(
    fwd_messages: Optional[list[dict[str, Any]]],
    reply_message: Optional[dict[str, Any]],
) -> list[dict[str, Any]]:
    nested: list[dict[str, Any]] = []
    stack: list[dict[str, Any]] = []
    if reply_message:
        stack.append(reply_message)
    if fwd_messages:
        stack.extend(reversed(fwd_messages))
    while stack:
        current = stack.pop()
        if not isinstance(current, dict):
            continue
        nested.append(current)
        if current.get("fwd_messages"):
            stack.extend(reversed(current["fwd_messages"]))
        if current.get("reply_message"):
            stack.append(current["reply_message"])
    return nested


def proof_attachments(
    items: list[dict[str, Any]],
    fwd_messages: Optional[list[dict[str, Any]]] = None,
    reply_message: Optional[dict[str, Any]] = None,
) -> list[str]:
    refs: list[str] = []
    seen: set[str] = set()
    _collect_attachments(items, refs, seen)
    for nested in _walk_nested_messages(fwd_messages, reply_message):
        _collect_attachments(nested.get("attachments") or [], refs, seen)
    return refs


def extract_proof_notes(
    items: list[dict[str, Any]],
    fwd_messages: Optional[list[dict[str, Any]]] = None,
    reply_message: Optional[dict[str, Any]] = None,
) -> list[str]:
    notes: list[str] = []
    for item in items or ():
        if item.get("type") == "link":
            url = (item.get("link") or {}).get("url")
            if url:
                notes.append(url)
    for nested in _walk_nested_messages(fwd_messages, reply_message):
        ntext = (nested.get("text") or "").strip()
        if ntext:
            notes.append(f"Переслано: {ntext}")
        for item in nested.get("attachments") or ():
            if item.get("type") == "link":
                url = (item.get("link") or {}).get("url")
                if url:
                    notes.append(url)
    return notes


def _collect_urls(items: list[dict[str, Any]], urls: list[str], seen: set[str]) -> None:
    for item in items or ():
        kind = item.get("type")
        media = item.get(kind) or {} if kind else {}
        url = ""
        if kind == "photo":
            sizes = media.get("sizes") or []
            if sizes:
                best = max(sizes, key=lambda s: (s.get("width", 0) * s.get("height", 0)))
                url = best.get("url") or ""
        elif kind == "doc":
            url = media.get("url") or ""
        elif kind == "video":
            url = media.get("player") or ""
            if not url and media.get("owner_id") is not None and media.get("id") is not None:
                url = f"https://vk.com/video{media['owner_id']}_{media['id']}"
        elif kind == "wall":
            owner_id = media.get("owner_id") if media.get("owner_id") is not None else media.get("from_id")
            if owner_id is not None and media.get("id") is not None:
                url = f"https://vk.com/wall{owner_id}_{media['id']}"
        if url and url not in seen:
            seen.add(url)
            urls.append(url)


def extract_proof_urls(
    items: list[dict[str, Any]],
    fwd_messages: Optional[list[dict[str, Any]]] = None,
    reply_message: Optional[dict[str, Any]] = None,
) -> list[str]:
    """Резервные прямые ссылки на вложения на случай, если VK не даст переслать приватный файл."""
    urls: list[str] = []
    seen: set[str] = set()
    _collect_urls(items, urls, seen)
    for nested in _walk_nested_messages(fwd_messages, reply_message):
        _collect_urls(nested.get("attachments") or [], urls, seen)
    return urls
