"""Веб-приложение AUCA Tracker: JSON API + статика из папки web/.

Запуск: .venv/bin/python server.py
Mac:     http://localhost:8765
Телефон: http://<IP твоего Mac>:8765 (в той же Wi-Fi сети) — адрес печатается при старте.
"""
from __future__ import annotations

import datetime as dt
import json
import mimetypes
import os
import re
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

import moodle
from db import DB

BASE = Path(__file__).resolve().parent


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


WEB = BASE / "web"
load_env(BASE / ".env")

TZ = ZoneInfo(os.environ.get("TIMEZONE", "Asia/Bishkek"))
PORT = int(os.environ.get("PORT", "8765"))
# 0.0.0.0 — доступно телефону в той же Wi-Fi; 127.0.0.1 — только этому Mac (и через Tailscale serve)
HOST = os.environ.get("HOST", "0.0.0.0").strip() or "0.0.0.0"
PIN = os.environ.get("APP_PIN", "").strip()
MOODLE_URL = os.environ.get("MOODLE_ICAL_URL", "").strip()
# Файл, который скачивается кнопкой «Экспорт» в календаре e-Course
MOODLE_FILE = Path(os.path.expanduser(os.environ.get("MOODLE_ICAL_FILE", "~/Downloads/icalexport.ics")))
MOODLE_EVERY_H = float(os.environ.get("MOODLE_SYNC_HOURS", "3"))

db = DB(str(BASE / "tracker.db"))
lock = threading.Lock()


def today() -> dt.date:
    return dt.datetime.now(TZ).date()


def import_moodle(text: str, source: str) -> dict:
    result = moodle.sync(db, moodle.parse_ical(text, TZ), today())
    print(f"Moodle ({source}): новых {len(result['new'])}, изменено {len(result['updated'])}", flush=True)
    return result


def moodle_file_if_changed() -> str | None:
    """Текст файла экспорта, если он появился или обновился с прошлого импорта."""
    try:
        mtime = str(MOODLE_FILE.stat().st_mtime)
    except OSError:
        return None
    if db.get("moodle_file_mtime") == mtime:
        return None
    text = MOODLE_FILE.read_text(encoding="utf-8", errors="replace")
    db.set("moodle_file_mtime", mtime)
    return text


def moodle_watcher():
    """Фоном: файл экспорта проверяем каждую минуту, ссылку — раз в MOODLE_SYNC_HOURS."""
    last_url = 0.0
    while True:
        try:
            with lock:
                text = moodle_file_if_changed()
                if text and "BEGIN:VCALENDAR" in text:
                    import_moodle(text, MOODLE_FILE.name)
            if MOODLE_URL and time.time() - last_url > MOODLE_EVERY_H * 3600:
                last_url = time.time()
                text = moodle.fetch_ical(MOODLE_URL)
                with lock:
                    import_moodle(text, "ссылка")
        except Exception as e:  # сеть и т.п. — попробуем позже
            print(f"Moodle: ошибка синхронизации: {e}", flush=True)
        time.sleep(60)


def state() -> dict:
    rows = lambda rs: [dict(r) for r in rs]
    return {
        "today": today().isoformat(),
        "subjects": rows(db.subjects()),
        "classes": rows(db.classes()),
        "tasks": rows(db.pending_tasks()),
        "moodle": bool(MOODLE_URL) or MOODLE_FILE.exists(),
    }


class ApiError(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


def need(body: dict, key: str) -> str:
    v = str(body.get(key, "")).strip()
    if not v:
        raise ApiError(400, f"Не заполнено поле: {key}")
    return v


def do_api(method: str, path: str, body: dict):
    if method == "GET" and path == "/api/state":
        return state()

    if method == "POST" and path == "/api/subjects":
        name = re.sub(r"\s+", "_", need(body, "name"))
        if not db.add_subject(name):
            raise ApiError(409, "Такой предмет уже есть")
        return state()

    m = re.fullmatch(r"/api/subjects/(\d+)", path)
    if m and method == "DELETE":
        db.delete_subject(int(m.group(1)))
        return state()

    m = re.fullmatch(r"/api/subjects/(\d+)/rename", path)
    if m and method == "POST":
        # пробелы → «_»: в приложении видно как пробел, а в Telegram имя остаётся одним словом
        name = re.sub(r"\s+", "_", need(body, "name"))
        if not db.rename_subject(int(m.group(1)), name):
            raise ApiError(409, "Предмет с таким названием уже есть")
        return state()

    if method == "POST" and path == "/api/classes":
        weekday = int(need(body, "weekday"))
        time = need(body, "time")
        if not (0 <= weekday <= 6 and re.fullmatch(r"\d\d:\d\d", time)):
            raise ApiError(400, "Неверный день или время")
        db.add_class(int(need(body, "subject_id")), weekday, time, str(body.get("room", "")).strip())
        return state()

    m = re.fullmatch(r"/api/classes/(\d+)", path)
    if m and method == "DELETE":
        db.delete_class(int(m.group(1)))
        return state()

    if method == "POST" and path == "/api/tasks":
        kind = need(body, "kind")
        due = need(body, "due")
        if kind not in ("hw", "exam"):
            raise ApiError(400, "kind должен быть hw или exam")
        dt.date.fromisoformat(due)
        db.add_task(int(need(body, "subject_id")), kind, due, need(body, "text"))
        return state()

    m = re.fullmatch(r"/api/tasks/(\d+)/(done|undone)", path)
    if m and method == "POST":
        (db.mark_done if m.group(2) == "done" else db.mark_undone)(int(m.group(1)))
        return state()

    m = re.fullmatch(r"/api/tasks/(\d+)/notes", path)
    if m and method == "POST":
        db.set_task_fields(int(m.group(1)), notes=str(body.get("notes", ""))[:5000])
        return state()

    m = re.fullmatch(r"/api/tasks/(\d+)", path)
    if m and method == "DELETE":
        db.delete_task(int(m.group(1)))
        return state()

    if method == "POST" and path == "/api/sync":
        if MOODLE_URL:
            result = import_moodle(moodle.fetch_ical(MOODLE_URL), "ссылка")
        elif MOODLE_FILE.exists():
            result = import_moodle(MOODLE_FILE.read_text(encoding="utf-8", errors="replace"), MOODLE_FILE.name)
        else:
            raise ApiError(400, "Moodle не подключён: экспортируй календарь в e-Course или добавь MOODLE_ICAL_URL в .env")
        return {**state(), "synced": {"new": len(result["new"]), "updated": len(result["updated"])}}

    raise ApiError(404, "Нет такого метода")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # потише в консоли
        if not self.path.startswith("/api/state"):
            super().log_message(fmt, *args)

    def _send(self, status: int, payload: bytes, ctype: str, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store" if ctype.startswith("application/json") else "no-cache")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, status: int, obj):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _api(self, method: str):
        if PIN and self.headers.get("X-PIN", "") != PIN:
            return self._json(401, {"error": "Нужен PIN"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            with lock:
                self._json(200, do_api(method, self.path.split("?")[0], body))
        except ApiError as e:
            self._json(e.status, {"error": str(e)})
        except (ValueError, KeyError) as e:
            self._json(400, {"error": f"Неверные данные: {e}"})
        except Exception as e:  # сеть Moodle и т.п.
            self._json(500, {"error": str(e)})

    def _static(self):
        rel = self.path.split("?")[0].lstrip("/") or "index.html"
        f = (WEB / rel).resolve()
        if WEB not in f.parents or not f.is_file():
            f = WEB / "index.html"
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        if f.suffix == ".webmanifest":
            ctype = "application/manifest+json"
        if ctype.startswith("text/") or ctype.endswith(("javascript", "json")):
            ctype += "; charset=utf-8"
        self._send(200, f.read_bytes(), ctype)

    def do_GET(self):
        self._api("GET") if self.path.startswith("/api/") else self._static()

    def do_POST(self):
        self._api("POST")

    def do_DELETE(self):
        self._api("DELETE")


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    threading.Thread(target=moodle_watcher, daemon=True).start()
    print(f"AUCA Tracker запущен")
    print(f"  Mac:     http://localhost:{PORT}")
    print(f"  Телефон: http://{lan_ip()}:{PORT}  (тот же Wi-Fi)")
    print("  PIN: " + ("включён" if PIN else "ВЫКЛЮЧЕН — задай APP_PIN в .env, если сеть общая"))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
