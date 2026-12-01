import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_DIR / ".env", override=False)

DATA_FILE = PROJECT_DIR / ((os.getenv("DOBRO_DATA_FILE") or "").strip() or "data.json")
LOG_FILE = PROJECT_DIR / ((os.getenv("DOBRO_LOG_FILE") or "").strip() or "dobro_bot.log")
try:
    ADMIN_IDS = {int(value) for value in os.getenv("VK_ADMIN_IDS", "").split(",") if value.strip()}
    if any(admin_id <= 0 for admin_id in ADMIN_IDS):
        raise ValueError
except ValueError:
    raise SystemExit("VK_ADMIN_IDS должен содержать положительные числовые ID через запятую.") from None


def connection_settings() -> tuple[str, int]:
    token = os.getenv("VK_TOKEN", "").strip()
    if not token:
        raise SystemExit("Укажите токен сообщества в VK_TOKEN в файле .env.")
    raw_group_id = os.getenv("VK_GROUP_ID", "").strip()
    if not raw_group_id:
        raise SystemExit("Укажите числовой ID сообщества в VK_GROUP_ID в файле .env.")
    try:
        group_id = int(raw_group_id)
        if group_id <= 0:
            raise ValueError
    except ValueError:
        raise SystemExit("Укажите положительный числовой ID сообщества в VK_GROUP_ID.") from None
    return token, group_id
