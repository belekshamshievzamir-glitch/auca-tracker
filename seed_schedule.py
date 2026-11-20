"""Загрузить своё расписание из schedule.json в tracker.db (можно запускать повторно — дублей не будет).

  cp schedule.example.json schedule.json   # и отредактируй под себя
  .venv/bin/python seed_schedule.py

schedule.json — личный файл, в git не попадает. Расписание можно вести и прямо в приложении
(вкладка «Предметы»), этот скрипт просто быстрый способ внести всё сразу.

Формат: список предметов
  {"name": "Ethics",                      — короткое имя без пробелов (для Telegram-команд)
   "codes": ["BUS230", "Sidorova"],       — код курса и/или фамилия преподавателя, как в Moodle:
                                            по ним задания из e-Course попадут в этот предмет
   "classes": [["Вт", "12:45", "NC/309V"]]} — день, время, аудитория
"""
import json
import sys
from pathlib import Path

import logic
from db import DB

BASE = Path(__file__).resolve().parent


def load(path: Path) -> list:
    data = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for s in data:
        slots = []
        for day, time, *room in s.get("classes", []):
            wd, t = logic.parse_weekday(str(day)), logic.parse_time(str(time))
            if wd is None or t is None:
                raise ValueError(f"{s['name']}: не понял день/время {day} {time}")
            slots.append((wd, t, room[0] if room else ""))
        out.append((s["name"].replace(" ", ""), s.get("codes", []), slots))
    return out


def seed(db: DB, schedule: list) -> int:
    added = 0
    for name, codes, slots in schedule:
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
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else BASE / "schedule.json"
    if not path.exists():
        sys.exit(f"Нет файла {path.name}. Скопируй schedule.example.json в schedule.json и впиши свои пары.")
    n = seed(DB(str(BASE / "tracker.db")), load(path))
    print(f"Готово: добавлено пар — {n}")
