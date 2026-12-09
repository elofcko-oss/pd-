import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

if "dotenv" not in sys.modules:
    try:
        import dotenv
    except ImportError:
        _dotenv = types.ModuleType("dotenv")
        _dotenv.load_dotenv = lambda *a, **kw: None
        sys.modules["dotenv"] = _dotenv

if "requests" not in sys.modules:
    try:
        import requests
    except ImportError:
        _requests = types.ModuleType("requests")

        class _RequestException(Exception):
            pass

        _requests.RequestException = _RequestException
        sys.modules["requests"] = _requests

if "vk_api" not in sys.modules:
    try:
        import vk_api
    except ImportError:
        _vk_api = types.ModuleType("vk_api")
        _vk_exc = types.ModuleType("vk_api.exceptions")

        class _VkApiError(Exception):
            def __init__(self, msg="VK Error", code=None):
                super().__init__(msg)
                self.code = code

        _vk_exc.VkApiError = _VkApiError
        _vk_api.exceptions = _vk_exc
        sys.modules["vk_api"] = _vk_api
        sys.modules["vk_api.exceptions"] = _vk_exc

os.environ.setdefault("VK_TOKEN", "test_token")
os.environ.setdefault("VK_GROUP_ID", "222000111")
os.environ.setdefault("VK_ADMIN_IDS", "9001,9002")

from dobro_bot import admin, config, content, home_eco, router, storage, vk, weekly_habit


class FakeVKMessages:
    def __init__(self):
        self.sent: list[dict] = []

    def send(self, **kwargs):
        self.sent.append(kwargs)
        return len(self.sent)


class FakeVKUsers:
    NAMES = {
        1001: ("Анна", "Иванова"),
        1002: ("Борис", "Петров"),
        9001: ("Яна", "Трофимова"),
        9002: ("Ольга", "Кузнецова"),
    }

    def get(self, user_ids=None):
        if user_ids in self.NAMES:
            first, last = self.NAMES[user_ids]
            return [{"first_name": first, "last_name": last}]
        return []


class FakeVK:
    def __init__(self):
        self.messages = FakeVKMessages()
        self.users = FakeVKUsers()


class HighDefectsRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="dobro_unittest_")
        self.data_path = Path(self._tmpdir.name) / "data.json"
        self._orig_storage_file = storage.DATA_FILE
        self._orig_config_file = config.DATA_FILE
        self._orig_vk = vk.vk
        self._orig_send_delay = vk.SEND_DELAY
        self._orig_backoffs = vk.RETRY_BACKOFFS
        self._orig_admin_ids = set(config.ADMIN_IDS)

        storage.DATA_FILE = self.data_path
        config.DATA_FILE = self.data_path
        config.ADMIN_IDS.clear()
        config.ADMIN_IDS.update({9001, 9002})
        admin.ADMIN_IDS = config.ADMIN_IDS
        router.ADMIN_IDS = config.ADMIN_IDS

        self.fake_vk = FakeVK()
        vk.vk = self.fake_vk
        vk.SEND_DELAY = 0.0
        vk.RETRY_BACKOFFS = (0.0,)
        router.reset_rate_limits()

        self._cmid = 0
        self.data = storage.load_data()

    def tearDown(self) -> None:
        storage.DATA_FILE = self._orig_storage_file
        config.DATA_FILE = self._orig_config_file
        config.ADMIN_IDS.clear()
        config.ADMIN_IDS.update(self._orig_admin_ids)
        admin.ADMIN_IDS = config.ADMIN_IDS
        router.ADMIN_IDS = config.ADMIN_IDS
        vk.vk = self._orig_vk
        vk.SEND_DELAY = self._orig_send_delay
        vk.RETRY_BACKOFFS = self._orig_backoffs
        router.reset_rate_limits()
        self._tmpdir.cleanup()

    def send(
        self,
        from_id: int,
        text: str = "",
        *,
        peer_id: int | None = None,
        payload: dict | None = None,
        attachments: list | None = None,
    ) -> list[dict]:
        self._cmid += 1
        msg = {
            "from_id": from_id,
            "peer_id": peer_id if peer_id is not None else from_id,
            "text": text,
            "conversation_message_id": self._cmid,
            "attachments": attachments or [],
        }
        if payload is not None:
            msg["payload"] = json.dumps(payload, ensure_ascii=False)
        start = len(self.fake_vk.messages.sent)
        router.handle_message(self.data, msg)
        return self.fake_vk.messages.sent[start:]

    def register_user(self, uid: int, name: str) -> None:
        self.send(uid, "Начало")
        self.send(uid, name)

    def test_bug01_admin_keyboard_preserved_after_commands(self) -> None:
        msgs = self.send(9001, "/admin")
        self.assertEqual(json.loads(msgs[0]["keyboard"]), admin.ADMIN_KEYBOARD)

        panel_buttons = [
            ("Заявки", "/submissions"),
            ("Вопросы", "/questions"),
            ("Рейтинг", "/top"),
            ("Аукцион", "/auction_status"),
            ("Встроенные активности", "/builtins"),
            ("Аудит", "/audit"),
            ("Справка", "/help"),
        ]
        for label, cmd in panel_buttons:
            reply = self.send(9001, label, payload={"admin_cmd": cmd})[0]
            self.assertEqual(
                json.loads(reply["keyboard"]),
                admin.ADMIN_KEYBOARD,
                f"После нажатия «{label}» ({cmd}) админ-клавиатура была заменена",
            )

        self.send(9001, "/new_quiz")
        self.send(9001, "Квиз форума")
        self.send(9001, "10 1")
        self.send(9001, "Столица Сурского края?\nСамара\nПенза\nОтвет: 2")
        done_msg = self.send(9001, "Готово")[0]
        self.assertEqual(json.loads(done_msg["keyboard"]), admin.ADMIN_KEYBOARD)

        gc_reply = self.send(9001, "/submissions", peer_id=2000000001)[0]
        self.assertNotIn("keyboard", gc_reply)

        menu_msg = self.send(9001, "Меню")[0]
        self.assertEqual(json.loads(menu_msg["keyboard"]), vk.MAIN_KEYBOARD)

    def test_bug02_push_notifications_do_not_overwrite_active_keyboard(self) -> None:
        self.register_user(1001, "Анна")
        self.register_user(1002, "Борис")

        self.send(1001, "Фиксация результатов")
        self.send(1001, "3")
        self.send(1001, "Мем про форум")

        self.send(1001, "Задать вопрос")
        self.send(1001, "Во сколько открытие?")

        self.send(9001, "/coins +1000 1001 старт")
        self.send(9001, "/coins +1000 1002 старт")
        self.send(9001, "/auction_start 1 50")
        self.send(1001, "Ставка 500", payload={"auction_bid": 500, "lot_id": 1})
        self.send(1002, "Ставка 550", payload={"auction_bid": 550, "lot_id": 1})

        self.send(1001, "Мои экопривычки")
        self.assertEqual(self.data["users"]["1001"]["state"], "eco_module")

        for admin_cmd in ("/review 1 принято", "/answer 1 В 10:00", "/coins +10 1001 бонус", "/auction_finish"):
            msgs = self.send(9001, admin_cmd)
            user_push = next(m for m in msgs if m["peer_id"] == 1001)
            self.assertNotIn(
                "keyboard",
                user_push,
                f"Push-уведомление от {admin_cmd} перезаписало клавиатуру активного теста",
            )

        warn_msg = None
        for _ in range(15):
            for m in self.send(1001, "некорректный ввод"):
                if "Слишком много сообщений" in m["message"]:
                    warn_msg = m
        self.assertIsNotNone(warn_msg)
        self.assertNotIn("keyboard", warn_msg)

    def test_bug03_no_state_leaks_on_rejections_and_stale_auction(self) -> None:
        self.register_user(1001, "Анна")

        self.send(1001, "Фиксация результатов")
        self.send(1001, "4")
        self.send(1001, "Сертификат от 15.05")

        self.send(1001, "Фиксация результатов")
        refuse = self.send(1001, "4")[0]
        self.assertIn("только 1 раз", refuse["message"])
        self.assertIsNone(self.data["users"]["1001"]["state"])

        eco_start = self.send(1001, "Мои экопривычки")[0]
        self.assertIn("1/10.", eco_start["message"])
        self.assertEqual(self.data["users"]["1001"]["state"], "eco_module")

        stale = self.send(1001, "Ставка 500", payload={"auction_bid": 500, "lot_id": 99})[0]
        self.assertIn("уже завершён", stale["message"])
        self.assertIsNone(self.data["users"]["1001"]["state"])
        self.assertIn("habits", self.data["users"]["1001"].get("paused_modules", {}))

        self.send(9001, "/coins +1000 1001 баланс")
        self.send(9001, "/auction_start 1 50")
        self.send(1001, "Своя ставка", payload={"auction_custom": True, "lot_id": 1})
        self.assertEqual(self.data["users"]["1001"]["state"], "waiting_auction_bid")
        self.send(1001, "100")
        self.assertIsNone(self.data["users"]["1001"]["state"])

    def test_bug04_multiline_title_sanitized_for_vk_keyboard(self) -> None:
        self.send(9001, "/new_quiz")
        self.send(9001, "Квиз\nвторая\r\nстрока")
        self.send(9001, "10 1")
        self.send(9001, "Вопрос?\nВариант 1\nВариант 2\nОтвет: 1")
        self.send(9001, "Готово")

        self.assertEqual(self.data["builtin_activities"][0]["title"], "Квиз вторая строка")

        self.register_user(1001, "Анна")
        act_msg = self.send(1001, "Список активностей")[0]
        kb = json.loads(act_msg["keyboard"])
        for row in kb["buttons"]:
            for btn in row:
                label = btn["action"]["label"]
                self.assertNotIn("\n", label)
                self.assertNotIn("\r", label)
                self.assertGreaterEqual(len(label), 1)
                self.assertLessEqual(len(label), 40)

        direct_kb = vk.make_keyboard([["Линия1\nЛиния2", "  \n  "]])
        self.assertEqual(direct_kb["buttons"][0][0]["action"]["label"], "Линия1 Линия2")
        self.assertEqual(direct_kb["buttons"][0][1]["action"]["label"], "Кнопка")

    def test_bug05_auto_recover_from_bak_when_data_corrupted(self) -> None:
        self.register_user(1001, "Анна")
        self.send(9001, "/coins +250 1001 бонус")
        storage.save_data(self.data)

        bak_path = self.data_path.with_name(self.data_path.name + ".bak")
        self.assertTrue(bak_path.exists())

        self.data_path.write_text("{corrupted json", encoding="utf-8")

        with self.assertLogs(level="ERROR"):
            recovered = storage.load_data()
        self.assertEqual(recovered["users"]["1001"]["balance"], 250)

    def test_bug06_empty_env_paths_and_non_positive_admin_ids(self) -> None:
        env_patch = {
            "DOBRO_DATA_FILE": "",
            "DOBRO_LOG_FILE": "   ",
            "VK_ADMIN_IDS": "9001, 9002",
        }
        with mock.patch.dict(os.environ, env_patch, clear=False), mock.patch("dotenv.load_dotenv"):
            importlib.reload(config)
            self.assertEqual(config.DATA_FILE, config.PROJECT_DIR / "data.json")
            self.assertEqual(config.LOG_FILE, config.PROJECT_DIR / "dobro_bot.log")
            self.assertEqual(config.ADMIN_IDS, {9001, 9002})

        for bad_admins in ("0", "-100", "9001,-5"):
            with (
                mock.patch.dict(os.environ, {"VK_ADMIN_IDS": bad_admins}, clear=False),
                mock.patch("dotenv.load_dotenv"),
            ):
                with self.assertRaises(SystemExit, msg=f"Не отклонён VK_ADMIN_IDS={bad_admins!r}"):
                    importlib.reload(config)

        with mock.patch("dotenv.load_dotenv"):
            importlib.reload(config)

    def test_core_smoke_eco_rbac_and_reset(self) -> None:
        self.register_user(1001, "Анна")
        self.send(1001, "Мои экопривычки")
        with mock.patch.object(router, "BURST_LIMIT", 0):
            for answer in ("1", "3", "1", "3", "1", "3", "2", "2", "3", "1"):
                self.send(1001, answer)
        self.assertEqual(self.data["users"]["1001"]["balance"], 20)

        self.send(1001, "/coins +9999 1001 попытка")
        self.assertEqual(self.data["users"]["1001"]["balance"], 20)

        self.send(9001, "/reset_coins confirm")
        self.assertEqual(self.data["event_number"], 2)
        self.assertEqual(self.data["users"]["1001"]["balance"], 0)

    def test_eco_content_ten_items_and_vk_keyboards(self) -> None:
        self.assertEqual(len(content.MODULES), 3)
        for module in content.MODULES:
            self.assertEqual(len(module.questions), 10, f"В модуле «{module.title}» должно быть 10 вопросов")
            self.assertEqual(module.maximum, 20)
            for q in module.questions:
                self.assertTrue(q.text.strip())
                self.assertTrue(q.feedback.strip())
                self.assertEqual(len(q.choices), len(q.points))
                self.assertGreaterEqual(len(q.choices), 2)

        self.assertEqual(len(home_eco.TIPS), 10)
        self.assertEqual(len(weekly_habit.TASKS), 10)

        self.register_user(1001, "Анна")

        home_open = self.send(1001, home_eco.TITLE)[0]
        home_kb = json.loads(home_open["keyboard"])
        self.assertLessEqual(len(home_kb["buttons"]), 10)
        home_labels = [btn["action"]["label"] for row in home_kb["buttons"] for btn in row]
        for label in home_labels:
            self.assertLessEqual(len(label), 40)
        for topic in home_eco.TIPS:
            self.assertIn(topic, home_labels)
        self.assertIn("Список активностей", home_labels)

        with mock.patch.object(router, "BURST_LIMIT", 0):
            for topic in home_eco.TIPS:
                self.send(1001, topic)
        self.assertTrue(
            any(item.get("module") == "home_tips" for item in self.data["users"]["1001"]["completed"]),
            "После прочтения всех 10 советов модуль «Экология дома» должен отмечаться выполненным",
        )

        self.send(1001, "Меню")
        weekly_open = self.send(1001, weekly_habit.TITLE)[0]
        weekly_kb = json.loads(weekly_open["keyboard"])
        self.assertLessEqual(len(weekly_kb["buttons"]), 10)
        weekly_labels = [btn["action"]["label"] for row in weekly_kb["buttons"] for btn in row]
        for label in weekly_labels:
            self.assertLessEqual(len(label), 40)
        for task in weekly_habit.TASKS:
            self.assertIn(task, weekly_labels)
        self.assertIn("Список активностей", weekly_labels)

        self.send(1001, "Своя бутылка")
        self.send(1001, "Записать результат")
        self.send(1001, "Носил многоразовую бутылку всю неделю.")
        self.assertTrue(
            any(item.get("module") == "weekly_habit" for item in self.data["users"]["1001"]["completed"]),
            "Отчёт по «Экопривычке недели» должен сохраняться в истории",
        )

    def test_last_messages_scoped_by_group_id_and_deduplicates(self) -> None:
        self.register_user(1001, "Анна")
        # Старый формат data.json от прежнего сообщества (без group_id в ключе).
        self.data["users"]["1001"]["last_messages"] = {"1001": 102}

        def deliver_for_group(group_id: int, cmid: int, text: str) -> list[dict]:
            start = len(self.fake_vk.messages.sent)
            router.handle_message(
                self.data,
                {
                    "from_id": 1001,
                    "peer_id": 1001,
                    "text": text,
                    "conversation_message_id": cmid,
                    "attachments": [],
                },
                group_id=group_id,
            )
            return self.fake_vk.messages.sent[start:]

        # Новое сообщество: номер 6 не должен пропускаться из-за 102 от прежней группы.
        first = deliver_for_group(333000444, 6, "Мой баланс ДОБРО.Коинов")
        self.assertEqual(len(first), 1)
        self.assertIn("баланс", first[0]["message"].casefold())
        self.assertEqual(self.data["users"]["1001"]["last_messages"].get("333000444:1001"), 6)

        # Повторная доставка того же сообщения #6 в том же сообществе игнорируется.
        duplicate = deliver_for_group(333000444, 6, "Мой баланс ДОБРО.Коинов")
        self.assertEqual(duplicate, [])

        # Следующее сообщение #7 в том же сообществе обрабатывается.
        next_msg = deliver_for_group(333000444, 7, "Мой баланс ДОБРО.Коинов")
        self.assertEqual(len(next_msg), 1)
        self.assertEqual(self.data["users"]["1001"]["last_messages"].get("333000444:1001"), 7)

        # Другое сообщество со счётчиком, начавшимся с 2, не конфликтует с 7 из первого.
        other_group = deliver_for_group(555000666, 2, "Мой баланс ДОБРО.Коинов")
        self.assertEqual(len(other_group), 1)
        self.assertEqual(self.data["users"]["1001"]["last_messages"].get("555000666:1001"), 2)
        self.assertEqual(self.data["users"]["1001"]["last_messages"].get("333000444:1001"), 7)


if __name__ == "__main__":
    unittest.main()
