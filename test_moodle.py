import datetime as dt
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

import moodle
from db import DB

TZ = ZoneInfo("Asia/Bishkek")
TODAY = dt.date(2026, 11, 20)
SCHEDULE = [
    ("DesignThinking", ["BUS-284", "Petrova"], [(1, "09:25", "NC/G24V")]),
    ("Challenges21", ["SS260", "Ivanova"], [(0, "10:50", "NC/404"), (2, "10:50", "NC/303")]),
]

SAMPLE = "\r\n".join([
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//Moodle Pty Ltd//NONSGML Moodle Version 2024100700//EN",
    "BEGIN:VEVENT",
    "UID:101@moodle.example",
    "SUMMARY:Essay 2 is due",
    "DESCRIPTION:Write 1000 words\\, MLA style",
    "CATEGORIES:ENG-101",
    "DTSTART:20261125T175900Z",
    "DTEND:20261125T175900Z",
    "END:VEVENT",
    "BEGIN:VEVENT",
    "UID:102@moodle.example",
    "SUMMARY:Quiz 3 opens",
    "CATEGORIES:MATH 120",
    "DTSTART:20261121T030000Z",
    "END:VEVENT",
    "BEGIN:VEVENT",
    "UID:103@moodle.example",
    "SUMMARY:Quiz 3 closes",
    "CATEGORIES:MATH 120",
    "DTSTART:20261122T175900Z",
    "END:VEVENT",
    "BEGIN:VEVENT",
    "UID:104@moodle.example",
    "SUMMARY:Very long assignment name that Moodle folds onto",
    "  the next line is due",
    "CATEGORIES:CS-110",
    "DTSTART:20261201T175900Z",
    "END:VEVENT",
    "BEGIN:VEVENT",
    "UID:105@moodle.example",
    "SUMMARY:Old homework is due",
    "CATEGORIES:CS-110",
    "DTSTART:20261001T175900Z",
    "END:VEVENT",
    "END:VCALENDAR",
])


class MoodleTests(unittest.TestCase):
    def test_parse(self):
        events = {e["uid"]: e for e in moodle.parse_ical(SAMPLE, TZ)}
        self.assertNotIn("102@moodle.example", events)  # «opens» пропускаем
        essay = events["101@moodle.example"]
        self.assertEqual(essay["title"], "Essay 2")
        self.assertEqual(essay["course"], "ENG-101")
        self.assertEqual(essay["kind"], "hw")
        self.assertEqual(essay["due"].strftime("%Y-%m-%d %H:%M"), "2026-11-25 23:59")  # UTC → Бишкек
        quiz = events["103@moodle.example"]
        self.assertEqual((quiz["kind"], quiz["course"]), ("exam", "MATH 120"))
        self.assertEqual(events["104@moodle.example"]["title"],
                         "Very long assignment name that Moodle folds onto the next line")

    def test_sync_dedup_update_and_done(self):
        db = DB(":memory:")
        events = moodle.parse_ical(SAMPLE, TZ)
        r1 = moodle.sync(db, events, TODAY)
        self.assertEqual(len(r1["new"]), 3)  # старое (октябрь) не импортируется
        self.assertEqual(len(moodle.sync(db, events, TODAY)["new"]), 0)  # повтор — без дублей

        moved = [dict(e) for e in events]
        moved[0]["due"] = moved[0]["due"] + dt.timedelta(days=2)
        r3 = moodle.sync(db, moved, TODAY)
        self.assertEqual(len(r3["updated"]), 1)

        tid = db.pending_tasks()[0]["id"]
        db.delete_task(tid)  # moodle-задание не удаляется, а закрывается
        moodle.sync(db, moved, TODAY)
        self.assertNotIn(tid, [t["id"] for t in db.pending_tasks()])

    def test_course_code_maps_to_seeded_subject(self):
        import seed_schedule
        db = DB(":memory:")
        self.assertEqual(seed_schedule.seed(db, SCHEDULE), 3)
        self.assertEqual(seed_schedule.seed(db, SCHEDULE), 0)  # повторный запуск без дублей
        ev = {"uid": "x1", "title": "Reflection 3", "course": "LAS/BUS-284.1 Fall 2026",
              "due": dt.datetime(2026, 11, 24, 23, 59, tzinfo=TZ), "kind": "hw"}
        moodle.sync(db, [ev], TODAY)
        self.assertEqual(db.pending_tasks()[0]["subject"], "DesignThinking")
        self.assertEqual(len(db.subjects()), 2)  # новый предмет не создан

    def test_real_ecourse_format(self):
        import seed_schedule
        db = DB(":memory:")
        seed_schedule.seed(db, SCHEDULE)
        ics = "\r\n".join([
            "BEGIN:VCALENDAR",
            "BEGIN:VEVENT", "UID:1@ecourse.auca.kg", "SUMMARY:Attendance C21C",
            "CATEGORIES:2026_Fall_HUM/SS260(Ivanova)", "DTSTART:20261123T045000Z", "END:VEVENT",
            "BEGIN:VEVENT", "UID:2@ecourse.auca.kg", "SUMMARY:WF 11 Science Fiction is due",
            "DESCRIPTION:If machines become more intelligent than humans\\, what should b",
            "\te our role?\\nYour initial post should be 300 words",
            "CATEGORIES:2026_Fall_HUM/SS260(Ivanova)", "DTSTART:20261123T150000Z", "END:VEVENT",
            "END:VCALENDAR",
        ])
        events = moodle.parse_ical(ics, TZ)
        self.assertEqual([e["uid"] for e in events], ["2@ecourse.auca.kg"])  # посещаемость отброшена
        moodle.sync(db, events, TODAY)
        t = db.pending_tasks()[0]
        self.assertEqual(t["subject"], "Challenges21")
        self.assertEqual(t["text"], "WF 11 Science Fiction")
        self.assertTrue(t["details"].startswith("If machines become more intelligent than humans, what should be our role?"))
        self.assertIn("Your initial post should be 300 words", t["details"])
        self.assertEqual((t["due_time"], t["source"]), ("21:00", "moodle"))
        self.assertTrue(t["link"].startswith("https://ecourse.auca.kg/calendar/view.php?view=day&time="))
        db.set_task_fields(t["id"], notes="мой план")
        moodle.sync(db, events, TODAY)  # повторная синхронизация не стирает заметки
        self.assertEqual(db.pending_tasks()[0]["notes"], "мой план")

    def test_course_name_for_unknown_course(self):
        self.assertEqual(moodle.course_name("2026_Fall_HUM/SS260(Ivanova)"), ("SS260_Ivanova", ["SS260", "Ivanova"]))
        self.assertEqual(moodle.course_name("2026_Fall_LAS/BUS284(Petrova)_2"), ("BUS284_Petrova", ["BUS284", "Petrova"]))
        self.assertEqual(moodle.course_name("ENG-101"), ("ENG-101", ["ENG-101"]))
        db = DB(":memory:")  # друг без своего расписания: предмет создаётся с понятным именем, повтор идёт туда же
        ev = {"uid": "a", "title": "WF 1", "course": "2026_Fall_HUM/SS260(Ivanova)",
              "due": dt.datetime(2026, 11, 23, 21, 0, tzinfo=TZ), "kind": "hw"}
        moodle.sync(db, [ev, {**ev, "uid": "b", "title": "WF 2"}], TODAY)
        self.assertEqual([s["name"] for s in db.subjects()], ["SS260_Ivanova"])
        self.assertTrue(db.rename_subject(db.subjects()[0]["id"], "Challenges"))
        moodle.sync(db, [{**ev, "uid": "c", "title": "WF 3"}], TODAY)
        self.assertEqual([s["name"] for s in db.subjects()], ["Challenges"])  # после переименования — туда же

    def test_schedule_file_format(self):
        import json, tempfile, seed_schedule
        f = Path(tempfile.mkdtemp()) / "s.json"
        f.write_text(json.dumps([{"name": "My Course", "codes": ["X1"], "classes": [["Пн", "9:25", "A1"], ["fri", "14:10"]]}]))
        self.assertEqual(seed_schedule.load(f), [("MyCourse", ["X1"], [(0, "09:25", "A1"), (4, "14:10", "")])])
        self.assertEqual(json.loads(Path("schedule.example.json").read_text())[0]["name"], "Calculus")

    def test_migration_on_old_db(self):
        import os, sqlite3, tempfile
        path = os.path.join(tempfile.mkdtemp(), "old.db")
        c = sqlite3.connect(path)
        c.executescript("CREATE TABLE tasks (id INTEGER PRIMARY KEY, subject_id INTEGER, kind TEXT, due TEXT, text TEXT, done INTEGER DEFAULT 0);")
        c.close()
        db = DB(path)
        cols = [r["name"] for r in db.conn.execute("PRAGMA table_info(tasks)")]
        self.assertIn("uid", cols)


if __name__ == "__main__":
    unittest.main()
