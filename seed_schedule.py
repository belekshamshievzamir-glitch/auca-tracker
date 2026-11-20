"""Загружает расписание Fall 2026 в tracker.db. Можно запускать повторно — дублей не будет.

Запуск: .venv/bin/python seed_schedule.py
"""
from pathlib import Path

from db import DB

# имя в боте (без пробелов), коды курса для Moodle, пары: (день 0=Пн, время, аудитория)
# Коды — то, по чему задание из Moodle попадает в предмет. В e-Course курс называется
# например «2026_Fall_HUM/SS260(Galimova)», поэтому кроме кода курса указана фамилия преподавателя.
SCHEDULE = [
    ("DesignThinking", ["BUS-284", "Chigibaeva"], [(1, "09:25", "NC/G24V"), (3, "09:25", "NC/G35")]),
    ("Challenges21", ["SS-253", "SS260", "Galimova"], [(0, "10:50", "NC/404"), (2, "10:50", "NC/303")]),
    ("Geography", ["GEO-208", "Duishonakunov"], [(3, "10:50", "NC/C03")]),
    ("Basketball", ["SPO-113", "Zaitsev"], [(0, "12:45", "NC/GYM3"), (2, "12:45", "NC/GYM3")]),
    ("Ethics", ["BUS-230", "Abdraeva"], [(1, "12:45", "NC/309V")]),
    ("Entrepreneurship", ["SE-207", "Usenov"], [(0, "14:10", "NC/405"), (2, "14:10", "NC/405")]),
    ("Kyrgyz", ["KLL-203", "Samudinova"], [(1, "14:10", "NC/403")]),
    ("Sciences", ["LAS-100", "Asanov", "Mambetov"], [(1, "15:35", "NC/434V"), (3, "15:35", "NC/430I")]),
]


def seed(db: DB) -> int:
    added = 0
    for name, codes, slots in SCHEDULE:
        db.add_subject(name)
        sid = next(s["id"] for s in db.find_subject(name) if s["name"].lower() == name.lower())
        for code in codes:
            db.add_code(sid, code)
        for weekday, time, room in slots:
            if not db.has_class(sid, weekday, time):
                db.add_class(sid, weekday, time, room)
                added += 1
    return added


if __name__ == "__main__":
    n = seed(DB(str(Path(__file__).resolve().parent / "tracker.db")))
    print(f"Готово: добавлено пар — {n}")
