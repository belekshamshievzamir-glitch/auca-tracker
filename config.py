"""Настройки, которые пользователь вводит в самом приложении (экран «Настройки»).

Хранятся в tracker.db (таблица settings, ключи cfg_*). Если в базе значения ещё нет —
берётся из .env, так что старые установки продолжают работать без изменений.
Пустая строка в базе = «выключено», даже если в .env что-то есть.
"""
from __future__ import annotations

import os
import re
from typing import Optional

import httpx

from db import DB

# ключ в приложении → переменная в .env (для совместимости) и значение по умолчанию
KEYS = {
    "moodle_url": ("MOODLE_ICAL_URL", ""),
    "bot_token": ("BOT_TOKEN", ""),
    "morning_time": ("MORNING_TIME", "08:00"),
    "evening_time": ("EVENING_TIME", "20:00"),
    "app_pin": ("APP_PIN", ""),
}
SECRET = {"moodle_url", "bot_token", "app_pin"}
TIME_RE = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
TOKEN_RE = re.compile(r"\d{5,}:[A-Za-z0-9_-]{30,}")


def get(db: DB, key: str) -> str:
    env, default = KEYS[key]
    v = db.get("cfg_" + key)
    if v is None:
        v = os.environ.get(env, default)
    return (v or "").strip()


def set(db: DB, key: str, value: str) -> None:  # noqa: A001 — как у db.set
    if key not in KEYS:
        raise KeyError(key)
    db.set("cfg_" + key, (value or "").strip())


def from_env(db: DB, key: str) -> bool:
    return db.get("cfg_" + key) is None and bool(os.environ.get(KEYS[key][0], "").strip())


def normalize_time(value: str) -> str:
    v = (value or "").strip()
    if re.fullmatch(r"\d:\d\d", v):
        v = "0" + v
    if not TIME_RE.fullmatch(v):
        raise ValueError("Время в формате ЧЧ:ММ, например 08:00")
    return v


def check_moodle_url(url: str) -> str:
    url = (url or "").strip()
    if not url.startswith("https://"):
        raise ValueError("Ссылка должна начинаться с https://")
    if "export_execute.php" not in url or "authtoken=" not in url:
        raise ValueError("Это не ссылка экспорта календаря. Нужна ссылка вида …/calendar/export_execute.php?…authtoken=…")
    return url


def check_bot_token(token: str) -> str:
    token = (token or "").strip()
    if not TOKEN_RE.fullmatch(token):
        raise ValueError("Не похоже на токен бота. Он выглядит так: 1234567890:AAH…")
    return token


def telegram_me(token: str) -> dict:
    """Проверяет токен у Telegram; возвращает данные бота (username и т.д.)."""
    r = httpx.get(f"https://api.telegram.org/bot{token}/getMe", timeout=15)
    data = r.json()
    if not data.get("ok"):
        raise ValueError("Telegram не принял токен — скопируй его из @BotFather ещё раз")
    return data["result"]


def telegram_send(token: str, chat_id: str, text: str) -> None:
    r = httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                   json={"chat_id": int(chat_id), "text": text}, timeout=15)
    if not r.json().get("ok"):
        raise ValueError("Telegram не отправил сообщение — нажми Start у бота и попробуй снова")


def public(db: DB) -> dict:
    """То, что видит приложение: секреты не отдаём целиком."""
    url = get(db, "moodle_url")
    token = get(db, "bot_token")
    host = re.match(r"https://([^/]+)", url)
    return {
        "moodle_set": bool(url),
        "moodle_host": host.group(1) if host else "",
        "moodle_from_env": from_env(db, "moodle_url"),
        "bot_set": bool(token),
        "bot_username": db.get("bot_username") or "",
        "telegram_linked": bool(db.get("owner_chat_id")),
        "morning_time": get(db, "morning_time"),
        "evening_time": get(db, "evening_time"),
        "pin_set": bool(get(db, "app_pin")),
    }
