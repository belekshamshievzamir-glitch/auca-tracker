"""Чистая логика: разбор дат/времени и сборка напоминаний. Без Telegram, чтобы легко тестировать."""
from __future__ import annotations

import datetime as dt
from typing import Iterable, List, Optional

WEEKDAYS = {
    "пн": 0, "понедельник": 0, "mon": 0, "monday": 0,
    "вт": 1, "вторник": 1, "tue": 1, "tuesday": 1,
    "ср": 2, "среда": 2, "wed": 2, "wednesday": 2,
    "чт": 3, "четверг": 3, "thu": 3, "thursday": 3,
    "пт": 4, "пятница": 4, "fri": 4, "friday": 4,
    "сб": 5, "суббота": 5, "sat": 5, "saturday": 5,
    "вс": 6, "воскресенье": 6, "sun": 6, "sunday": 6,
}
WEEKDAY_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

KIND_LABEL = {"hw": "ДЗ", "exam": "Экзамен/квиз"}


def parse_weekday(s: str) -> Optional[int]:
    return WEEKDAYS.get(s.strip().lower().rstrip("."))


def parse_time(s: str) -> Optional[str]:
    """'9:00' / '09.00' -> '09:00'."""
    s = s.strip().replace(".", ":")
    try:
        t = dt.datetime.strptime(s, "%H:%M").time()
    except ValueError:
        return None
    return t.strftime("%H:%M")


def parse_date(s: str, today: dt.date) -> Optional[dt.date]:
    """Понимает: сегодня, завтра, послезавтра, день недели (ближайший после сегодня),
    25.11, 25.11.2026, 2026-11-25."""
    s = s.strip().lower()
    if s in ("сегодня", "today"):
        return today
    if s in ("завтра", "tomorrow"):
        return today + dt.timedelta(days=1)
    if s in ("послезавтра",):
        return today + dt.timedelta(days=2)
    wd = parse_weekday(s)
    if wd is not None:
        delta = (wd - today.weekday()) % 7 or 7
        return today + dt.timedelta(days=delta)
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    try:
        d = dt.datetime.strptime(s, "%d.%m").date().replace(year=today.year)
    except ValueError:
        return None
    if d < today - dt.timedelta(days=30):  # 05.01, введённое в декабре, — это следующий год
        d = d.replace(year=today.year + 1)
    return d


def fmt_date(d: dt.date) -> str:
    return f"{WEEKDAY_SHORT[d.weekday()]}, {d.strftime('%d.%m')}"


def _days_word(n: int) -> str:
    if n == 0:
        return "сегодня"
    if n == 1:
        return "завтра"
    if n % 10 == 1 and n % 100 != 11:
        w = "день"
    elif n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        w = "дня"
    else:
        w = "дней"
    return f"через {n} {w}"


def _class_line(c) -> str:
    room = f" (ауд. {c['room']})" if c["room"] else ""
    return f"• {c['time']} — {c['subject']}{room}"


def _task_line(t, today: Optional[dt.date] = None) -> str:
    when = ""
    if today is not None:
        due = dt.date.fromisoformat(t["due"])
        when = f" — {_days_word((due - today).days)}" if due >= today else f" — было {fmt_date(due)}"
    return f"• [{t['id']}] {t['subject']}: {t['text']}{when}"


def classes_on(classes: Iterable, day: dt.date) -> List:
    return sorted((c for c in classes if c["weekday"] == day.weekday()), key=lambda c: c["time"])


def day_summary(day: dt.date, today: dt.date, classes: Iterable, tasks: Iterable, title: str) -> str:
    """Расписание + что сдать в этот день."""
    classes, tasks = list(classes), list(tasks)
    lines = [f"📅 {title} ({fmt_date(day)})"]
    todays = classes_on(classes, day)
    if todays:
        lines.append("\nПары:")
        lines += [_class_line(c) for c in todays]
    due = [t for t in tasks if t["due"] == day.isoformat()]
    if due:
        lines.append("\nСдать / написать:")
        lines += [f"• [{t['id']}] {KIND_LABEL[t['kind']]} — {t['subject']}: {t['text']}" for t in due]
    if not todays and not due:
        lines.append("Ничего нет — свободный день 🎉")
    return "\n".join(lines)


def evening_digest(today: dt.date, classes: Iterable, tasks: Iterable, exam_horizon: int = 3) -> str:
    """Вечернее напоминание: что завтра, к чему готовиться, что горит."""
    classes, tasks = list(classes), list(tasks)
    tomorrow = today + dt.timedelta(days=1)
    lines = [f"🌙 На завтра ({fmt_date(tomorrow)})"]

    due_tomorrow = [t for t in tasks if t["due"] == tomorrow.isoformat()]
    hw = [t for t in due_tomorrow if t["kind"] == "hw"]
    exams_tomorrow = [t for t in due_tomorrow if t["kind"] == "exam"]
    if exams_tomorrow:
        lines.append("\n‼️ Завтра экзамен/квиз:")
        lines += [_task_line(t) for t in exams_tomorrow]
    if hw:
        lines.append("\n📝 Завтра сдать ДЗ:")
        lines += [_task_line(t) for t in hw]

    tmr_classes = classes_on(classes, tomorrow)
    if tmr_classes:
        lines.append("\n📚 Пары завтра — подготовься:")
        later = {}
        for t in tasks:
            if t["due"] > tomorrow.isoformat():
                later.setdefault(t["subject"], []).append(t)
        for c in tmr_classes:
            lines.append(_class_line(c))
            for t in later.get(c["subject"], []):
                lines.append(f"   ↳ ещё висит: {t['text']} ({_days_word((dt.date.fromisoformat(t['due']) - today).days)})")

    soon = [
        t for t in tasks
        if t["kind"] == "exam" and 2 <= (dt.date.fromisoformat(t["due"]) - today).days <= exam_horizon
    ]
    if soon:
        lines.append("\n⏳ Скоро экзамены — начинай готовиться:")
        lines += [_task_line(t, today) for t in soon]

    overdue = [t for t in tasks if t["due"] < today.isoformat()]
    if overdue:
        lines.append("\n🔥 Просрочено (отметь /done или сдай):")
        lines += [_task_line(t, today) for t in overdue]

    if len(lines) == 1:
        lines.append("Завтра ничего нет — отдыхай 🎉")
    return "\n".join(lines)


def week_summary(today: dt.date, classes: Iterable, tasks: Iterable) -> str:
    classes, tasks = list(classes), list(tasks)
    lines = ["🗓 Ближайшие 7 дней"]
    for i in range(7):
        d = today + dt.timedelta(days=i)
        cls = classes_on(classes, d)
        due = [t for t in tasks if t["due"] == d.isoformat()]
        if not cls and not due:
            continue
        lines.append(f"\n{fmt_date(d)}")
        lines += [_class_line(c) for c in cls]
        lines += [f"• 📌 [{t['id']}] {KIND_LABEL[t['kind']]} — {t['subject']}: {t['text']}" for t in due]
    if len(lines) == 1:
        lines.append("Пусто.")
    return "\n".join(lines)
