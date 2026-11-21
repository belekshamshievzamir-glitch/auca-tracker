"""Импорт дедлайнов из Moodle через экспорт календаря (iCal-ссылка).

Пароль от Moodle не нужен: в Moodle → Календарь → «Экспорт календаря» генерируется
личная ссылка с токеном только для чтения календаря. Её кладут в .env как MOODLE_ICAL_URL.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import List, Optional
from zoneinfo import ZoneInfo

EXAM_WORDS = re.compile(r"quiz|exam|midterm|\bfinal\s+(test|exam|presentation)|\btest\b|тест|экзамен|квиз|контрольн", re.I)
# Moodle присылает пары событий «Quiz opens» / «Quiz closes» — открытие не дедлайн
OPENS = re.compile(r"(\bopens|открывается|начинается)\s*$", re.I)
# Отметки посещаемости — не задания
NOT_TASK = re.compile(r"^\s*(attendance|посещаемость)", re.I)
DUE_SUFFIX = re.compile(r"\s*(is due|closes|должно быть выполнено|закрывается|срок сдачи)\s*$", re.I)


def _unfold(text: str) -> List[str]:
    lines: List[str] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _unescape(v: str) -> str:
    return v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _parse_dt(value: str, params: str, tz: ZoneInfo) -> Optional[dt.datetime]:
    value = value.strip()
    try:
        if "VALUE=DATE" in params.upper() or len(value) == 8:
            d = dt.datetime.strptime(value, "%Y%m%d")
            return d.replace(hour=23, minute=59, tzinfo=tz)
        if value.endswith("Z"):
            return dt.datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc).astimezone(tz)
        m = re.search(r"TZID=([^;:]+)", params)
        src = ZoneInfo(m.group(1)) if m else tz
        return dt.datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=src).astimezone(tz)
    except (ValueError, KeyError):
        return None


def _detail(desc: str, limit: int = 90) -> str:
    """Первая содержательная строка описания: суть задания, а не общие слова и не ссылка."""
    for line in desc.splitlines():
        line = line.strip().lstrip("-•*0123456789. ").strip()
        if not line or line.endswith(":") or line.startswith("http"):
            continue
        return line if len(line) <= limit else line[:limit].rsplit(" ", 1)[0] + "…"
    return ""


def parse_ical(text: str, tz: ZoneInfo) -> List[dict]:
    """Возвращает список событий: uid, title, course, due (datetime в tz), kind."""
    events, cur = [], None
    for line in _unfold(text):
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT":
            if cur is not None:
                events.append(cur)
            cur = None
        elif cur is not None and ":" in line:
            head, value = line.split(":", 1)
            name, _, params = head.partition(";")
            cur[name.upper()] = (params, value)

    out = []
    for e in events:
        uid = e.get("UID", ("", ""))[1].strip()
        summary = _unescape(e.get("SUMMARY", ("", ""))[1]).strip()
        if not uid or not summary or OPENS.search(summary) or NOT_TASK.search(summary):
            continue
        start = e.get("DTSTART")
        due = _parse_dt(start[1], start[0], tz) if start else None
        if due is None:
            continue
        course = _unescape(e.get("CATEGORIES", ("", ""))[1]).split(",")[0].strip()
        title = DUE_SUFFIX.sub("", summary) or summary
        out.append({
            "uid": uid,
            "title": title,
            "detail": _detail(_unescape(e.get("DESCRIPTION", ("", ""))[1])),
            "description": _unescape(e.get("DESCRIPTION", ("", ""))[1]).strip(),
            "course": course or "Moodle",
            "due": due,
            "kind": "exam" if EXAM_WORDS.search(summary) else "hw",
        })
    return out


def fetch_ical(url: str) -> str:
    import httpx  # уже стоит вместе с python-telegram-bot

    r = httpx.get(url, timeout=30, follow_redirects=True)
    r.raise_for_status()
    if "BEGIN:VCALENDAR" not in r.text:
        raise ValueError("По ссылке пришёл не календарь — проверь MOODLE_ICAL_URL (возможно, токен устарел).")
    return r.text


def course_name(category: str) -> tuple:
    """«2026_Fall_HUM/SS260(Ivanova)_2» → ("SS260_Ivanova", ["SS260", "Ivanova"]).

    Имя без пробелов (для Telegram-команд, в приложении «_» показывается пробелом), плюс коды,
    по которым следующие задания этого курса попадут в тот же предмет. Предмет потом можно переименовать.
    """
    s = re.sub(r"^\d{4}_(fall|spring|summer|winter)_", "", category.strip(), flags=re.I)
    s = re.sub(r"_\d+$", "", s)  # номер группы в конце
    m = re.search(r"\(([^)]+)\)", s)
    teacher = re.sub(r"\W+", "", m.group(1)) if m else ""
    code = re.sub(r"\(.*?\)", "", s).split("/")[-1]
    code = re.sub(r"[^\w-]+", "", code)
    name = "_".join(p for p in (code, teacher) if p) or "Moodle"
    return name, [p for p in (code, teacher) if p]


def sync(db, events: List[dict], today: dt.date) -> dict:
    """Записывает события в БД. Возвращает {'new': [...], 'updated': [...]}."""
    new, updated = [], []
    for ev in events:
        if ev["due"].date() < today - dt.timedelta(days=1):
            continue  # старьё не тащим
        subject_id = db.subject_by_course(ev["course"])
        if subject_id is None:
            name, codes = course_name(ev["course"])
            existing = [s for s in db.find_subject(name) if s["name"].lower() == name.lower()]
            if not existing:
                db.add_subject(name)
                existing = [s for s in db.find_subject(name) if s["name"].lower() == name.lower()]
            subject_id = existing[0]["id"]
            for c in codes:
                db.add_code(subject_id, c)
        # В списке — коротко (название), всё остальное — в карточке задания
        text = ev["title"]
        host = ev["uid"].split("@", 1)[1] if "@" in ev["uid"] else ""
        link = f"https://{host}/calendar/view.php?view=day&time={int(ev['due'].timestamp())}" if host else None
        status = db.upsert_external_task(
            ev["uid"], subject_id, ev["kind"], ev["due"].date().isoformat(), text,
            details=ev.get("description") or "", due_time=ev["due"].strftime("%H:%M"),
            link=link, source="moodle",
        )
        if status == "new":
            new.append({**ev, "text": text})
        elif status == "updated":
            updated.append({**ev, "text": text})
    return {"new": new, "updated": updated}
