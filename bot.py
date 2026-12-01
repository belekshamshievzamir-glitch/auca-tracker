"""Личный Telegram-бот: предметы, расписание, ДЗ, экзамены и напоминания."""
from __future__ import annotations

import datetime as dt
import functools
import logging
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from telegram import BotCommand, Update
from telegram.ext import Application, CommandHandler, ContextTypes

import asyncio

import config
import logic
import moodle
from db import DB

BASE = Path(__file__).resolve().parent


def load_env(path: Path) -> None:
    """Минимальный загрузчик .env (KEY=VALUE), чтобы не тянуть лишнюю зависимость."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env(BASE / ".env")
TZ = ZoneInfo(os.environ.get("TIMEZONE", "Asia/Bishkek"))
EXAM_HORIZON = int(os.environ.get("EXAM_HORIZON_DAYS", "3"))
MOODLE_EVERY_H = float(os.environ.get("MOODLE_SYNC_HOURS", "3"))

db = DB(str(BASE / "tracker.db"))
logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)

def cfg(key: str) -> str:
    return config.get(db, key)


def help_text() -> str:
    return f"""Команды:

Предметы и расписание
/subject Calc — добавить предмет (имя без пробелов)
/class Calc пн 10:50 210 — пара: предмет, день, время, [аудитория]
/subjects — предметы и расписание (с id)
/delclass 3 · /delsubject 2 — удалить

Задания
/hw Calc завтра задачи 1-10 — ДЗ
/exam Calc 28.11 Midterm гл. 1-4 — экзамен/квиз
Дата: сегодня, завтра, послезавтра, пн…вс, 25.11, 25.11.2026
/tasks — все незакрытые
/task 5 — подробности: что сделать, ссылка, заметки
/done 5 — сделано · /deltask 5 — удалить

Обзор
/today · /tomorrow · /week
/evening — показать вечернее напоминание прямо сейчас

Moodle
/sync — подтянуть дедлайны из Moodle сейчас (и так каждые {MOODLE_EVERY_H:g} ч)

Напоминания приходят сами: утром в {cfg("morning_time")} (что сегодня) и вечером в {cfg("evening_time")} (что завтра + к чему готовиться).
Время, Moodle и всё остальное меняются в приложении: Настройки.
Предмет можно писать началом названия: «cal» найдёт «Calc»."""


def today() -> dt.date:
    return dt.datetime.now(TZ).date()


def owner_only(handler):
    @functools.wraps(handler)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        owner = db.get("owner_chat_id")
        if owner is None or str(update.effective_chat.id) != owner:
            await update.message.reply_text("Это личный бот. Напиши /start, если ты владелец.")
            return
        await handler(update, context)
    return wrapper


def resolve_subject(query: str):
    found = db.find_subject(query)
    if len(found) == 1:
        return found[0], None
    if not found:
        names = ", ".join(s["name"] for s in db.subjects()) or "пока нет"
        return None, f"Предмет «{query}» не найден. Есть: {names}. Добавить: /subject {query}"
    return None, "Несколько совпадений: " + ", ".join(s["name"] for s in found) + ". Уточни."


def parse_id(context) -> int | None:
    try:
        return int(context.args[0])
    except (IndexError, ValueError):
        return None


# ---------- handlers ----------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = str(update.effective_chat.id)
    owner = db.get("owner_chat_id")
    if owner is None:
        db.set("owner_chat_id", chat_id)
        await update.message.reply_text("Привет! Ты теперь владелец этого бота 👋\n\n" + help_text())
    elif owner == chat_id:
        await update.message.reply_text(help_text())
    else:
        await update.message.reply_text("Это личный бот, у него уже есть владелец.")


@owner_only
async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(help_text())


@owner_only
async def subject_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if len(context.args) != 1:
        await update.message.reply_text("Формат: /subject Calc (одно слово, без пробелов)")
        return
    name = context.args[0]
    if db.add_subject(name):
        await update.message.reply_text(f"✅ Предмет {name} добавлен. Теперь пары: /class {name} пн 10:50 210")
    else:
        await update.message.reply_text(f"{name} уже есть.")


@owner_only
async def subjects_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    subs = db.subjects()
    if not subs:
        await update.message.reply_text("Предметов пока нет. Добавь: /subject Calc")
        return
    by_subject = {}
    for c in db.classes():
        by_subject.setdefault(c["subject_id"], []).append(c)
    lines = ["📚 Предметы"]
    for s in subs:
        lines.append(f"\n[{s['id']}] {s['name']}")
        for c in by_subject.get(s["id"], []):
            room = f", ауд. {c['room']}" if c["room"] else ""
            lines.append(f"   пара [{c['id']}]: {logic.WEEKDAY_SHORT[c['weekday']]} {c['time']}{room}")
    await update.message.reply_text("\n".join(lines))


@owner_only
async def class_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if len(context.args) < 3:
        await update.message.reply_text("Формат: /class Calc пн 10:50 [аудитория]")
        return
    subject, err = resolve_subject(context.args[0])
    if err:
        await update.message.reply_text(err)
        return
    weekday = logic.parse_weekday(context.args[1])
    time = logic.parse_time(context.args[2])
    if weekday is None or time is None:
        await update.message.reply_text("Не понял день или время. Пример: /class Calc пн 10:50 210")
        return
    room = " ".join(context.args[3:])
    db.add_class(subject["id"], weekday, time, room)
    await update.message.reply_text(
        f"✅ {subject['name']}: {logic.WEEKDAY_SHORT[weekday]} {time}" + (f", ауд. {room}" if room else "")
    )


@owner_only
async def delclass_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cid = parse_id(context)
    ok = cid is not None and db.delete_class(cid)
    await update.message.reply_text("🗑 Пара удалена." if ok else "Формат: /delclass <id из /subjects>")


@owner_only
async def delsubject_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sid = parse_id(context)
    ok = sid is not None and db.delete_subject(sid)
    await update.message.reply_text(
        "🗑 Предмет удалён вместе с его парами и заданиями." if ok else "Формат: /delsubject <id из /subjects>"
    )


async def _add_task(update: Update, context: ContextTypes.DEFAULT_TYPE, kind: str):
    cmd = "/hw" if kind == "hw" else "/exam"
    if len(context.args) < 3:
        await update.message.reply_text(f"Формат: {cmd} Calc завтра текст задания")
        return
    subject, err = resolve_subject(context.args[0])
    if err:
        await update.message.reply_text(err)
        return
    due = logic.parse_date(context.args[1], today())
    if due is None:
        await update.message.reply_text("Не понял дату. Можно: завтра, пт, 25.11, 25.11.2026")
        return
    text = " ".join(context.args[2:])
    tid = db.add_task(subject["id"], kind, due.isoformat(), text)
    await update.message.reply_text(
        f"✅ [{tid}] {logic.KIND_LABEL[kind]} — {subject['name']}: {text}\nСрок: {logic.fmt_date(due)}"
    )


@owner_only
async def hw_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _add_task(update, context, "hw")


@owner_only
async def exam_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _add_task(update, context, "exam")


@owner_only
async def tasks_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tasks = db.pending_tasks()
    if not tasks:
        await update.message.reply_text("Незакрытых заданий нет 🎉")
        return
    t0 = today()
    lines = ["📋 Незакрытые задания"]
    for t in tasks:
        due = dt.date.fromisoformat(t["due"])
        mark = "🔥 " if due < t0 else ""
        lines.append(f"{mark}[{t['id']}] {logic.fmt_date(due)} · {logic.KIND_LABEL[t['kind']]} — {t['subject']}: {t['text']}")
    lines.append("\nПодробнее: /task <id> · Закрыть: /done <id>")
    await update.message.reply_text("\n".join(lines))


@owner_only
async def task_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tid = parse_id(context)
    t = next((x for x in db.pending_tasks() if x["id"] == tid), None) if tid is not None else None
    if t is None:
        await update.message.reply_text("Формат: /task <id> — id видно в /tasks")
        return
    due = dt.date.fromisoformat(t["due"])
    lines = [f"{'‼️ ' if t['kind'] == 'exam' else ''}{t['subject']}: {t['text']}",
             f"Срок: {logic.fmt_date(due)}" + (f", до {t['due_time']}" if t["due_time"] else "")]
    if t["details"]:
        details = t["details"] if len(t["details"]) <= 3000 else t["details"][:3000] + "…"
        lines += ["", "Что нужно сделать:", details]
    if t["notes"]:
        lines += ["", "Мои заметки:", t["notes"]]
    if t["link"]:
        lines += ["", t["link"]]
    lines += ["", f"Сделано: /done {t['id']}"]
    await update.message.reply_text("\n".join(lines), disable_web_page_preview=True)


@owner_only
async def done_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tid = parse_id(context)
    ok = tid is not None and db.mark_done(tid)
    await update.message.reply_text("✅ Готово, молодец!" if ok else "Не нашёл такое задание. Формат: /done <id>")


@owner_only
async def deltask_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tid = parse_id(context)
    ok = tid is not None and db.delete_task(tid)
    await update.message.reply_text("🗑 Удалено." if ok else "Формат: /deltask <id>")


@owner_only
async def today_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = today()
    await update.message.reply_text(logic.day_summary(t, t, db.classes(), db.pending_tasks(), "Сегодня"))


@owner_only
async def tomorrow_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = today()
    await update.message.reply_text(
        logic.day_summary(t + dt.timedelta(days=1), t, db.classes(), db.pending_tasks(), "Завтра")
    )


@owner_only
async def week_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(logic.week_summary(today(), db.classes(), db.pending_tasks()))


@owner_only
async def evening_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        logic.evening_digest(today(), db.classes(), db.pending_tasks(), EXAM_HORIZON)
    )


# ---------- Moodle ----------

async def run_moodle_sync() -> dict:
    text = await asyncio.to_thread(moodle.fetch_ical, cfg("moodle_url"))
    events = moodle.parse_ical(text, TZ)
    return moodle.sync(db, events, today())


def format_sync(result: dict) -> str:
    lines = []
    if result["new"]:
        lines.append("📥 Новое из Moodle:")
        lines += [f"• {e['course']}: {e['title']} — {logic.fmt_date(e['due'].date())} {e['due']:%H:%M}" for e in result["new"]]
    if result["updated"]:
        lines.append("\n✏️ Изменился срок/название:")
        lines += [f"• {e['course']}: {e['title']} — {logic.fmt_date(e['due'].date())} {e['due']:%H:%M}" for e in result["updated"]]
    return "\n".join(lines)


@owner_only
async def sync_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not cfg("moodle_url"):
        await update.message.reply_text("Moodle не подключён: вставь ссылку календаря в приложении → Настройки.")
        return
    try:
        result = await run_moodle_sync()
    except Exception as e:  # сеть, протухший токен и т.п.
        logging.exception("Moodle sync failed")
        await update.message.reply_text(f"Не получилось забрать календарь Moodle: {e}")
        return
    await update.message.reply_text(format_sync(result) or "Из Moodle ничего нового ✅")


async def new_tasks_job(context: ContextTypes.DEFAULT_TYPE):
    """Сообщает о каждом новом задании, откуда бы оно ни пришло: Moodle, почта или приложение."""
    owner = db.get("owner_chat_id")
    last = db.get("last_notified_task_id")
    max_id = db.conn.execute("SELECT COALESCE(MAX(id), 0) FROM tasks").fetchone()[0]
    if last is None or not owner:
        db.set("last_notified_task_id", str(max_id))  # при первом запуске старое не присылаем
        return
    fresh = [t for t in db.pending_tasks() if t["id"] > int(last)]
    db.set("last_notified_task_id", str(max_id))
    if not fresh:
        return
    t0 = today()
    lines = ["📥 Новое задание:" if len(fresh) == 1 else f"📥 Новых заданий: {len(fresh)}"]
    for t in sorted(fresh, key=lambda x: x["due"]):
        due = dt.date.fromisoformat(t["due"])
        when = "завтра" if (due - t0).days == 1 else "сегодня" if due == t0 else logic.fmt_date(due)
        kind = "‼️ " if t["kind"] == "exam" else ""
        lines.append(f"• {kind}{t['subject']} — {when}: {t['text']}")
    await context.bot.send_message(chat_id=int(owner), text="\n".join(lines))


# ---------- scheduled reminders ----------

async def morning_job(context: ContextTypes.DEFAULT_TYPE):
    owner = db.get("owner_chat_id")
    if owner:
        t = today()
        text = logic.day_summary(t, t, db.classes(), db.pending_tasks(), "Доброе утро! Сегодня")
        await context.bot.send_message(chat_id=int(owner), text=text)


async def evening_job(context: ContextTypes.DEFAULT_TYPE):
    owner = db.get("owner_chat_id")
    if owner:
        text = logic.evening_digest(today(), db.classes(), db.pending_tasks(), EXAM_HORIZON)
        await context.bot.send_message(chat_id=int(owner), text=text)


def _at(hhmm: str) -> dt.time:
    h, m = map(int, logic.parse_time(hhmm).split(":"))
    return dt.time(h, m, tzinfo=TZ)


async def post_init(app: Application):
    await app.bot.set_my_commands([
        BotCommand("today", "Что сегодня"),
        BotCommand("tomorrow", "Что завтра"),
        BotCommand("week", "Ближайшие 7 дней"),
        BotCommand("tasks", "Незакрытые задания"),
        BotCommand("hw", "Добавить ДЗ"),
        BotCommand("exam", "Добавить экзамен/квиз"),
        BotCommand("task", "Подробности задания"),
        BotCommand("done", "Отметить сделанным"),
        BotCommand("subjects", "Предметы и расписание"),
        BotCommand("sync", "Подтянуть дедлайны из Moodle"),
        BotCommand("help", "Все команды"),
    ])


HANDLERS = {
    "start": start, "help": help_cmd,
    "subject": subject_cmd, "subjects": subjects_cmd, "class": class_cmd,
    "delclass": delclass_cmd, "delsubject": delsubject_cmd,
    "hw": hw_cmd, "exam": exam_cmd, "tasks": tasks_cmd, "done": done_cmd, "task": task_cmd, "deltask": deltask_cmd,
    "today": today_cmd, "tomorrow": tomorrow_cmd, "week": week_cmd, "evening": evening_cmd,
    "sync": sync_cmd,
}


def live_config() -> tuple:
    """Если что-то из этого поменяли в приложении — бот перезапускается с новыми настройками."""
    return cfg("bot_token"), cfg("morning_time"), cfg("evening_time")


async def run_once(token: str, morning: str, evening: str) -> None:
    app = Application.builder().token(token).build()
    for name, fn in HANDLERS.items():
        app.add_handler(CommandHandler(name, fn))
    app.job_queue.run_daily(morning_job, time=_at(morning), name="morning")
    app.job_queue.run_daily(evening_job, time=_at(evening), name="evening")
    # Moodle синхронизирует server.py; бот только сообщает о новых заданиях
    app.job_queue.run_repeating(new_tasks_job, interval=300, first=5, name="new_tasks")
    async with app:
        await post_init(app)
        me = await app.bot.get_me()
        db.set("bot_username", me.username or "")
        await app.start()
        await app.updater.start_polling()
        logging.info("Бот @%s запущен. Утро %s, вечер %s (%s)", me.username, morning, evening, TZ)
        try:
            while live_config() == (token, morning, evening):
                await asyncio.sleep(5)
            logging.info("Настройки бота изменились — перезапускаю")
        finally:
            await app.updater.stop()
            await app.stop()


async def supervise() -> None:
    """Ждёт токен из Настроек, запускает бота, перезапускает при смене настроек или потере сети."""
    waiting = False
    while True:
        token, morning, evening = live_config()
        if not token:
            if not waiting:
                logging.info("Telegram выключен — вставь токен бота в приложении → Настройки")
                waiting = True
            await asyncio.sleep(5)
            continue
        waiting = False
        try:
            await run_once(token, morning, evening)
        except Exception as e:  # нет интернета, неверный токен и т.п.
            logging.warning("Telegram недоступен (%s), повтор через 30 с; приложение работает", type(e).__name__)
            await asyncio.sleep(30)


def main():
    try:
        asyncio.run(supervise())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
