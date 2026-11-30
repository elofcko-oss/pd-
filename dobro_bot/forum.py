"""Каталог форума «Сурские ласточки» 2026 и правила подачи результатов."""

ACTIVITIES = (
    ("Заявка на меру поддержки на ДОБРО.РФ", 20, "Прикрепи скриншот поданной заявки."),
    ("Активное участие на лекции", 50, "Укажи лекцию и свой вопрос или предложение спикеру."),
    ("Мем про форум", 30, "Пришли свой мем про форум."),
    ("Онлайн-курс на ДОБРО.РФ", 100, "Пришли электронный сертификат. Дата прохождения должна совпадать с датами форума. Засчитывается один раз за форум."),
    ("Пост о форуме во ВКонтакте", 200, "Пришли ссылку на пост с хештегами #СурскиеЛасточки2026 #Молодежь58 #ТвойПолетУспеха."),
    ("Статья в ДОБРО.МЕДИА", 300, "Пришли ссылку на статью о добром деле или форуме на ДОБРО.РФ."),
    ("Видео о форуме", 500, "Пришли видео, клип или ссылку на ролик о форуме."),
    ("Конкурс молодёжных проектов «Копилка идей»", 1000, "Пришли подтверждение участия в региональном конкурсе."),
    ("Гонка героев", 1500, "Пришли подтверждение участия в гонке."),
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
    for name, cost, instructions in ACTIVITIES:
        if not any(a["name"] == name for a in activities):
            activities.append({"name": name, "cost": cost, "instructions": instructions})
    for title, cost in SOUVENIRS:
        if not any(s["title"] == title for s in data["souvenirs"]):
            data["souvenirs"].append({"title": title, "cost": cost})


def course_claimed(data, uid):
    event = data.get("event_number", 1)
    return any(s["user_id"] == uid and s["activity"] == COURSE and s.get("event", 1) == event
               and s["status"] in ("на проверке", "принято") for s in data["submissions"])


def proof_attachments(items):
    refs = []
    for item in items:
        kind = item.get("type")
        if kind not in ("photo", "video", "doc"):
            continue
        media = item[kind]
        ref = f"{kind}{media['owner_id']}_{media['id']}"
        if media.get("access_key"):
            ref += "_" + media["access_key"]
        refs.append(ref)
    return refs
