import datetime as dt
import unittest

import logic
from db import DB

THU = dt.date(2026, 11, 19)  # четверг


class ParseTests(unittest.TestCase):
    def test_relative(self):
        self.assertEqual(logic.parse_date("завтра", THU), dt.date(2026, 11, 20))
        self.assertEqual(logic.parse_date("Послезавтра", THU), dt.date(2026, 11, 21))

    def test_weekday_is_next_occurrence(self):
        self.assertEqual(logic.parse_date("пт", THU), dt.date(2026, 11, 20))
        self.assertEqual(logic.parse_date("чт", THU), dt.date(2026, 11, 26))  # не сегодня, а через неделю
        self.assertEqual(logic.parse_date("mon", THU), dt.date(2026, 11, 23))

    def test_numeric(self):
        self.assertEqual(logic.parse_date("25.11", THU), dt.date(2026, 11, 25))
        self.assertEqual(logic.parse_date("05.01", dt.date(2026, 12, 20)), dt.date(2027, 1, 5))
        self.assertEqual(logic.parse_date("2026-12-01", THU), dt.date(2026, 12, 1))
        self.assertIsNone(logic.parse_date("когда-нибудь", THU))

    def test_time(self):
        self.assertEqual(logic.parse_time("9:00"), "09:00")
        self.assertEqual(logic.parse_time("10.50"), "10:50")
        self.assertIsNone(logic.parse_time("25:00"))


class DigestTests(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")
        self.db.add_subject("Calc")
        self.db.add_subject("English")
        calc = self.db.find_subject("cal")[0]["id"]
        eng = self.db.find_subject("eng")[0]["id"]
        self.db.add_class(calc, 4, "10:50", "210")      # пятница
        self.db.add_class(eng, 4, "09:00", "")           # пятница
        self.db.add_task(calc, "hw", "2026-11-20", "задачи 1-10")       # завтра
        self.db.add_task(calc, "exam", "2026-11-22", "Midterm")          # через 3 дня
        self.db.add_task(eng, "hw", "2026-11-17", "эссе")                # просрочено
        self.db.add_task(eng, "exam", "2026-11-20", "Quiz 3")            # завтра

    def test_evening(self):
        text = logic.evening_digest(THU, self.db.classes(), self.db.pending_tasks())
        print("\n" + text)
        self.assertIn("Завтра экзамен/квиз", text)
        self.assertIn("Quiz 3", text)
        self.assertIn("задачи 1-10", text)
        self.assertIn("09:00 — English", text)
        self.assertLess(text.index("09:00 — English"), text.index("10:50 — Calc"))
        self.assertIn("ещё висит: Midterm (через 3 дня)", text)
        self.assertIn("Просрочено", text)

    def test_done_hides_task(self):
        tid = self.db.pending_tasks()[0]["id"]
        self.assertTrue(self.db.mark_done(tid))
        self.assertFalse(self.db.mark_done(tid))
        self.assertNotIn(tid, [t["id"] for t in self.db.pending_tasks()])

    def test_empty_evening(self):
        text = logic.evening_digest(THU, [], [])
        self.assertIn("ничего нет", text)

    def test_today_and_week(self):
        fri = THU + dt.timedelta(days=1)
        text = logic.day_summary(fri, THU, self.db.classes(), self.db.pending_tasks(), "Завтра")
        self.assertIn("Пары:", text)
        self.assertIn("Сдать / написать", text)
        week = logic.week_summary(THU, self.db.classes(), self.db.pending_tasks())
        self.assertIn("Midterm", week)

    def test_subject_prefix_ambiguity(self):
        self.db.add_subject("Calc2")
        self.assertEqual(len(self.db.find_subject("calc")), 1)  # точное совпадение побеждает
        self.assertEqual(len(self.db.find_subject("ca")), 2)


if __name__ == "__main__":
    unittest.main()
