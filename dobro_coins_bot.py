import logging
import time

from requests import RequestException

from dobro_bot import vk
from dobro_bot.config import connection_settings
from dobro_bot.router import handle_message
from dobro_bot.storage import load_data


def run_bot() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    token, group_id = connection_settings()
    import vk_api
    from vk_api.bot_longpoll import VkBotEventType, VkBotLongPoll
    from vk_api.exceptions import VkApiError

    session = vk_api.VkApi(token=token)
    vk.vk = session.get_api()
    longpoll = VkBotLongPoll(session, group_id=group_id)
    data = load_data()
    logging.info("Бот ДОБРО.Коины запущен")
    while True:
        try:
            events = longpoll.check()
        except (RequestException, VkApiError, OSError) as error:
            logging.warning("Сбой связи с VK Long Poll (%s: %s). Повтор через 3 секунды.", type(error).__name__, error)
            time.sleep(3)
            continue
        for event in events:
            if event.type == VkBotEventType.MESSAGE_NEW and event.object.message.get("from_id", 0) > 0:
                try:
                    handle_message(data, event.object.message)
                except Exception:
                    logging.exception("Ошибка при обработке входящего сообщения от %s", event.object.message.get("from_id"))


if __name__ == "__main__":
    run_bot()
