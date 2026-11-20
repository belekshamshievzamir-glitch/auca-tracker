"""Одна команда для всего: приложение (телефон + Mac), синхронизация Moodle и Telegram-напоминания.

Запуск: .venv/bin/python run_all.py
"""
import os
import threading

import server

if __name__ == "__main__":
    srv = server.ThreadingHTTPServer((server.HOST, server.PORT), server.Handler)
    threading.Thread(target=server.moodle_watcher, daemon=True).start()
    print("AUCA Tracker запущен")
    print(f"  Mac:     http://localhost:{server.PORT}")
    if server.HOST in ("127.0.0.1", "localhost"):
        print("  Телефон: через Tailscale (tailscale serve), из общей Wi-Fi закрыто", flush=True)
    else:
        print(f"  Телефон: http://{server.lan_ip()}:{server.PORT}  (тот же Wi-Fi)", flush=True)

    if os.environ.get("BOT_TOKEN", "").strip():
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        import asyncio
        import time
        import bot  # Telegram-бот в главном потоке (так нужно библиотеке)
        while True:  # нет интернета / Telegram недоступен — приложение работает, бот переподключится
            try:
                asyncio.set_event_loop(asyncio.new_event_loop())
                bot.main()
                break  # остановили через Ctrl+C
            except KeyboardInterrupt:
                break
            except Exception as e:
                print(f"Telegram недоступен ({type(e).__name__}), повтор через 30 с; приложение работает", flush=True)
                time.sleep(30)
    else:
        print("  Telegram: выключен — вставь BOT_TOKEN в .env, чтобы получать напоминания", flush=True)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
