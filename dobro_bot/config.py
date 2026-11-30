import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_DIR / ".env", override=False)

DATA_FILE = PROJECT_DIR / os.getenv("DOBRO_DATA_FILE", "data.json")
try:
    ADMIN_IDS = {int(value) for value in os.getenv("VK_ADMIN_IDS", "").split(",") if value.strip()}
except ValueError:
    raise SystemExit("VK_ADMIN_IDS должен содержать числовые ID через запятую.") from None


def connection_settings() -> tuple[str, int]:
    token = os.getenv("VK_TOKEN", "").strip()
    if not token:
        raise SystemExit("Укажите токен сообщества в VK_TOKEN в файле .env.")
    try:
        group_id = int(os.getenv("VK_GROUP_ID", "240098258"))
        if group_id <= 0:
            raise ValueError
    except ValueError:
        raise SystemExit("Укажите положительный числовой ID сообщества в VK_GROUP_ID.") from None
    return token, group_id
