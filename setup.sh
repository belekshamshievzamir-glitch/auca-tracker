#!/bin/bash
# AUCA Tracker — установка одной командой (macOS).
#   ./setup.sh             установить / обновить настройки и включить автозапуск
#   ./setup.sh uninstall   выключить автозапуск
set -euo pipefail

LABEL="kg.auca.tracker"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
cd "$(dirname "$0")"
DIR="$(pwd -P)"

say()  { printf "\n\033[1m%s\033[0m\n" "$*"; }
ask()  { local q="$1" def="${2:-}" ans=""; read -r -p "$q " ans || true; printf '%s' "${ans:-$def}"; }

if [ "${1:-}" = "uninstall" ]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"
  say "Автозапуск выключен. Папку $DIR можно удалить вручную."
  exit 0
fi

[ "$(uname)" = "Darwin" ] || { echo "Этот установщик для macOS. На других системах см. README → «Запуск вручную»."; exit 1; }

# 1. macOS не даёт фоновым программам читать «Рабочий стол», «Документы» и «Загрузки»
case "$DIR" in
  "$HOME/Desktop"*|"$HOME/Documents"*|"$HOME/Downloads"*)
    say "Папка лежит в $DIR"
    echo "Отсюда автозапуск работать не будет: macOS не пускает фоновые программы в эту папку."
    if [ -e "$HOME/auca-tracker" ]; then
      echo "Перенеси папку вручную, например в $HOME/auca-tracker-2, и запусти ./setup.sh оттуда."; exit 1
    fi
    if [ "$(ask "Перенести в $HOME/auca-tracker? [Y/n]" Y)" != "n" ]; then
      mv "$DIR" "$HOME/auca-tracker"
      echo "Перенесено. Продолжаю оттуда…"
      exec "$HOME/auca-tracker/setup.sh"
    fi
    exit 1;;
esac

# 2. Python и зависимости
command -v python3 >/dev/null || { echo "Нужен python3. Запусти: xcode-select --install — и повтори."; exit 1; }
say "Ставлю зависимости…"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q --disable-pip-version-check -r requirements.txt
mkdir -p logs

# 3. Настройки (.env)
[ -f .env ] || cp .env.example .env
chmod 600 .env
setenv() { .venv/bin/python - "$1" "$2" <<'PY'
import sys; from pathlib import Path
key, val = sys.argv[1], sys.argv[2]
p = Path(".env"); lines = p.read_text().splitlines()
if any(l.startswith(key + "=") for l in lines):
    lines = [f"{key}={val}" if l.startswith(key + "=") else l for l in lines]
else:
    lines.append(f"{key}={val}")
p.write_text("\n".join(lines) + "\n")
PY
}
getenv() { grep -E "^$1=" .env | head -1 | cut -d= -f2- || true; }

say "Настройки (Enter — пропустить / оставить как есть)"
if [ -z "$(getenv BOT_TOKEN)" ]; then
  echo "Telegram-напоминания: создай бота в @BotFather (/newbot) и вставь его токен."
  v="$(ask "Токен бота:")"; [ -n "$v" ] && setenv BOT_TOKEN "$v"
fi
if [ -z "$(getenv MOODLE_ICAL_URL)" ]; then
  echo "Moodle: e-Course → Календарь → Экспорт календаря → «Все события», «Недавние и следующие 60 дней» → «Получить URL календаря»."
  v="$(ask "Ссылка календаря:")"; [ -n "$v" ] && setenv MOODLE_ICAL_URL "$v"
fi
if [ -z "$(getenv APP_PIN)" ]; then
  echo "PIN для входа в приложение с телефона (советую, если Wi-Fi общий)."
  v="$(ask "PIN (цифры):")"; [ -n "$v" ] && setenv APP_PIN "$v"
fi

# 4. Своё расписание из schedule.json (необязательно — можно вести в приложении)
if [ -f schedule.json ]; then .venv/bin/python seed_schedule.py; fi

# 5. Автозапуск при входе в macOS
if [ "${SKIP_AUTOSTART:-}" != "1" ]; then
  mkdir -p "$(dirname "$PLIST")"
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$DIR/.venv/bin/python</string><string>-u</string><string>$DIR/run_all.py</string>
  </array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$DIR/logs/tracker.log</string>
  <key>StandardErrorPath</key><string>$DIR/logs/tracker.log</string>
</dict>
</plist>
EOF
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$PLIST"
  sleep 4
fi

PORT="$(getenv PORT)"; PORT="${PORT:-8765}"
IP="$(ipconfig getifaddr en0 2>/dev/null || echo "<IP Mac>")"
say "Готово!"
echo "  Mac:     http://localhost:$PORT"
echo "  Телефон: http://$IP:$PORT  (в той же Wi-Fi; Safari → Поделиться → На экран «Домой»)"
[ -n "$(getenv BOT_TOKEN)" ] && echo "  Telegram: открой своего бота и нажми Start — он запомнит тебя как владельца."
echo "  Лог: $DIR/logs/tracker.log"
echo "  Приложение запускается само при входе в macOS. Выключить: ./setup.sh uninstall"
