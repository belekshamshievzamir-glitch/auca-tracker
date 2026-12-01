import os
import unittest
from unittest import mock

import config
import server
from db import DB

ICS = "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:s1@ecourse\r\nSUMMARY:Essay is due\r\nCATEGORIES:ENG-101\r\nDTSTART:20991201T175900Z\r\nEND:VEVENT\r\nEND:VCALENDAR"
URL = "https://ecourse.auca.kg/calendar/export_execute.php?userid=1&authtoken=abc&preset_what=all&preset_time=recentupcoming"
TOKEN = "1234567890:" + "A" * 35


class ConfigTests(unittest.TestCase):
    def test_env_fallback_and_override(self):
        db = DB(":memory:")
        with mock.patch.dict(os.environ, {"EVENING_TIME": "21:40", "MOODLE_ICAL_URL": URL}):
            self.assertEqual(config.get(db, "evening_time"), "21:40")  # старые установки из .env работают
            self.assertTrue(config.from_env(db, "moodle_url"))
            config.set(db, "evening_time", "22:00")
            self.assertEqual(config.get(db, "evening_time"), "22:00")  # приложение важнее .env
            config.set(db, "moodle_url", "")
            self.assertEqual(config.get(db, "moodle_url"), "")  # «отключить» работает, даже если в .env есть
        self.assertEqual(config.get(db, "morning_time"), "08:00")

    def test_validation(self):
        self.assertEqual(config.normalize_time("8:05"), "08:05")
        for bad in ("25:00", "8", "abc"):
            with self.assertRaises(ValueError):
                config.normalize_time(bad)
        with self.assertRaises(ValueError):
            config.check_moodle_url("https://ecourse.auca.kg/my/")
        with self.assertRaises(ValueError):
            config.check_bot_token("hello")
        self.assertEqual(config.check_bot_token(" " + TOKEN + " "), TOKEN)

    def test_public_hides_secrets(self):
        db = DB(":memory:")
        config.set(db, "moodle_url", URL)
        config.set(db, "bot_token", TOKEN)
        config.set(db, "app_pin", "1234")
        pub = str(config.public(db))
        for secret in ("authtoken", TOKEN, "1234"):
            self.assertNotIn(secret, pub)
        self.assertEqual(config.public(db)["moodle_host"], "ecourse.auca.kg")


class SettingsApiTests(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")
        for patcher in (mock.patch.object(server, "db", self.db),
                        # тесты не должны видеть настоящий .env
                        mock.patch.dict(os.environ, {env: "" for env, _ in config.KEYS.values()})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_connect_moodle_imports_right_away(self):
        with mock.patch.object(server.moodle, "fetch_ical", return_value=ICS):
            r = server.do_api("POST", "/api/settings", {"moodle_url": URL})
        self.assertEqual(r["synced"]["new"], 1)
        self.assertTrue(r["settings"]["moodle_set"])
        self.assertEqual(len(r["tasks"]), 1)

    def test_bad_moodle_page_is_rejected(self):
        with mock.patch.object(server.moodle, "fetch_ical", return_value="<html>login</html>"):
            with self.assertRaises(server.ApiError):
                server.do_api("POST", "/api/settings", {"moodle_url": URL})
        self.assertFalse(config.get(self.db, "moodle_url"))

    def test_bot_token_checked_with_telegram(self):
        with mock.patch.object(config, "telegram_me", return_value={"username": "my_auca_bot"}):
            r = server.do_api("POST", "/api/settings", {"bot_token": TOKEN})
        self.assertEqual(r["settings"]["bot_username"], "my_auca_bot")
        self.assertFalse(r["settings"]["telegram_linked"])
        with mock.patch.object(config, "telegram_me", side_effect=ValueError("bad")):
            with self.assertRaises(server.ApiError):
                server.do_api("POST", "/api/settings", {"bot_token": TOKEN[:-1] + "B"})
        self.assertEqual(config.get(self.db, "bot_token"), TOKEN)  # плохой токен не затёр хороший

    def test_times_and_pin(self):
        r = server.do_api("POST", "/api/settings", {"morning_time": "7:30", "evening_time": "21:40", "app_pin": "2468"})
        self.assertEqual((r["settings"]["morning_time"], r["settings"]["evening_time"]), ("07:30", "21:40"))
        self.assertTrue(r["settings"]["pin_set"])
        with self.assertRaises(server.ApiError):
            server.do_api("POST", "/api/settings", {"app_pin": "12"})


if __name__ == "__main__":
    unittest.main()
