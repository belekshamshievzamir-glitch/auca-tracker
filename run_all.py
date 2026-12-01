"""Одна команда для всего: приложение (телефон + Mac), синхронизация Moodle и Telegram-напоминания.

Запуск: .venv/bin/python run_all.py
Ссылку Moodle, токен бота, время напоминаний и PIN вводят в самом приложении → Настройки.
"""
import threading

import server

if __name__ == "__main__":
    srv = server.ThreadingHTTPServer((server.HOST, server.PORT), server.Handler)
    threading.Thread(target=server.moodle_watcher, daemon=True).start()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print("AUCA Tracker запущен")
    print(f"  Mac:     http://localhost:{server.PORT}")
    if server.HOST in ("127.0.0.1", "localhost"):
        print("  Телефон: через Tailscale (tailscale serve), из общей Wi-Fi закрыто", flush=True)
    else:
        print(f"  Телефон: http://{server.lan_ip()}:{server.PORT}  (тот же Wi-Fi)", flush=True)
    print("  Настройки (Moodle, Telegram, PIN): в приложении → значок шестерёнки", flush=True)

    import bot  # Telegram-бот: ждёт токен из Настроек и сам перезапускается при их изменении
    bot.main()
