"""Командная строка для автоматического импорта заданий (используется регулярной задачей Claude).

  python cli.py subjects                      — предметы, коды курсов и расписание (JSON)
  python cli.py pending                       — незакрытые задания (JSON)
  python cli.py seen ID [ID ...]              — какие письма уже обработаны (печатает обработанные id)
  python cli.py mark-seen ID [ID ...]         — пометить письма обработанными
  python cli.py add --uid U --subject S --kind hw|exam --due YYYY-MM-DD --text T [--details D --time HH:MM --link URL]
                                              — добавить/обновить задание (повтор с тем же uid не создаёт дубль)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from db import DB

db = DB(str(Path(__file__).resolve().parent / "tracker.db"))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("subjects")
    sub.add_parser("pending")
    for name in ("seen", "mark-seen"):
        sub.add_parser(name).add_argument("ids", nargs="+")
    a = sub.add_parser("add")
    a.add_argument("--uid", required=True)
    a.add_argument("--subject", required=True)
    a.add_argument("--kind", choices=["hw", "exam"], required=True)
    a.add_argument("--due", required=True)
    a.add_argument("--text", required=True)
    a.add_argument("--details", help="полные инструкции из письма/задания (что именно сделать)")
    a.add_argument("--time", help="HH:MM, если в задании указано время сдачи")
    a.add_argument("--link", help="ссылка на письмо или задание")
    a.add_argument("--source", default="gmail", help="откуда задание: gmail, moodle, …")
    args = p.parse_args(argv)

    if args.cmd == "subjects":
        codes = {}
        for r in db.conn.execute("SELECT subject_id, code FROM subject_codes"):
            codes.setdefault(r["subject_id"], []).append(r["code"])
        days = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
        out = []
        for s in db.subjects():
            out.append({
                "name": s["name"],
                "codes": codes.get(s["id"], []),
                "classes": [f"{days[c['weekday']]} {c['time']}" for c in db.classes() if c["subject_id"] == s["id"]],
            })
        print(json.dumps(out, ensure_ascii=False, indent=1))

    elif args.cmd == "pending":
        print(json.dumps([{k: t[k] for k in ("id", "subject", "kind", "due", "text", "uid")} for t in db.pending_tasks()],
                         ensure_ascii=False, indent=1))

    elif args.cmd == "seen":
        q = ",".join("?" * len(args.ids))
        for r in db.conn.execute(f"SELECT id FROM seen_emails WHERE id IN ({q})", args.ids):
            print(r["id"])

    elif args.cmd == "mark-seen":
        with db.conn:
            db.conn.executemany("INSERT OR IGNORE INTO seen_emails(id) VALUES (?)", [(i,) for i in args.ids])
        print(f"ok {len(args.ids)}")

    elif args.cmd == "add":
        dt.date.fromisoformat(args.due)
        match = [s for s in db.subjects() if s["name"].lower() == args.subject.lower()]
        if not match:
            sys.exit(f"Нет предмета {args.subject}. Есть: " + ", ".join(s["name"] for s in db.subjects()))
        status = db.upsert_external_task(
            args.uid, match[0]["id"], args.kind, args.due, args.text.strip(),
            details=(args.details or "").strip() or None, due_time=args.time, link=args.link, source=args.source,
        )
        print(status)


if __name__ == "__main__":
    main()
