import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import signal
import time

from requests import RequestException

from dobro_bot import vk
from dobro_bot.config import LOG_FILE, connection_settings
from dobro_bot.router import handle_message
from dobro_bot.storage import load_data, save_data


def _setup_logging() -> None:
    log_path = Path(LOG_FILE)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not root.handlers:
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        root.addHandler(console)
        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)


def run_bot() -> None:
    _setup_logging()
    token, group_id = connection_settings()
    import vk_api
    from vk_api.bot_longpoll import VkBotEventType, VkBotLongPoll
    from vk_api.exceptions import VkApiError

    running = True

    def _stop_handler(signum, _frame):
        nonlocal running
        logging.info("Получен сигнал %s — завершаем работу бота.", signum)
        running = False

    signal.signal(signal.SIGINT, _stop_handler)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _stop_handler)

    session = vk_api.VkApi(token=token)
    vk.vk = session.get_api()
    longpoll = VkBotLongPoll(session, group_id=group_id)
    data = load_data()
    logging.info("Бот ДОБРО.Коины запущен (group_id=%s)", group_id)

    consecutive_errors = 0
    try:
        while running:
            try:
                events = longpoll.check()
                consecutive_errors = 0
            except (RequestException, VkApiError, OSError) as error:
                consecutive_errors += 1
                backoff = min(30, 3 * consecutive_errors)
                logging.warning(
                    "Сбой связи с VK Long Poll #%s (%s: %s). Повтор через %s сек.",
                    consecutive_errors,
                    type(error).__name__,
                    error,
                    backoff,
                )
                time.sleep(backoff)
                if consecutive_errors >= 3 and running:
                    try:
                        longpoll = VkBotLongPoll(session, group_id=group_id)
                        logging.info("Сессия VK Long Poll пересоздана.")
                    except Exception as rebuild_err:
                        logging.warning("Не удалось пересоздать Long Poll (%s)", rebuild_err)
                continue
            for event in events:
                if not running:
                    break
                if event.type == VkBotEventType.MESSAGE_NEW and event.object.message.get("from_id", 0) > 0:
                    try:
                        event_group_id = getattr(event, "group_id", None) or group_id
                        handle_message(data, event.object.message, group_id=event_group_id)
                    except Exception:
                        logging.exception(
                            "Ошибка при обработке входящего сообщения от %s",
                            event.object.message.get("from_id"),
                        )
    except KeyboardInterrupt:
        logging.info("Остановка бота по Ctrl+C.")
    finally:
        save_data(data)
        logging.info("Данные сохранены, бот ДОБРО.Коины остановлен.")


if __name__ == "__main__":
    run_bot()
