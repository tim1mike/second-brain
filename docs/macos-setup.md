# Second Brain на macOS

Рабочая установка находится в `~/brain`. LaunchAgent, BrainBar, панель и MCP используют
эту папку. SQLite находится в `~/brain/data/brain.db`, статус рядом в `status.json`.
Храните `config.json`, данные, экспорт чатов и копии базы локально.

## Установка

Нужны Apple Command Line Tools с системным Python и SQLite FTS5. Для сжатой истории
Codex нужен `zstd` в PATH установки. Для полного коннектора GitHub нужен
авторизованный `gh`. Сборка BrainBar использует системный Swift.

```sh
git clone --branch codex/macos-local-install https://github.com/tim1mike/second-brain.git "$HOME/brain"
cd "$HOME/brain"
umask 077
cp -n config.local.example.json config.json
mkdir -p data inbox "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
chmod 600 config.json
bin/brain sync --no-summarize
bin/brain dashboard --open
```

Локальный шаблон включает Codex и загрузку ZIP-экспортов ChatGPT из `inbox/`.
Экспорт в `inbox/` добавляет переписку ChatGPT как источник. Веб-чат ChatGPT и локальный
клиент Codex имеют отдельные настройки подключения MCP.
Укажите нужные источники в `config.json`. Для обновления одного README поставьте
`sources.github.enabled` в `true` и задайте `sources.github.public_readme_repo` как
`owner/repo` публичного репозитория с веткой `main`. При значении `null` GitHub использует
штатный коннектор API. Параметры остальных источников есть в основном README.

Подготовьте LaunchAgent из штатного шаблона для своего пользователя.

```sh
cd "$HOME/brain"
/usr/bin/python3 - <<'PY'
from pathlib import Path
import plistlib

home = Path.home()
root = home / "brain"
name = "com.vladilen.brain-sync.plist"
job = plistlib.loads((root / "launchd" / name).read_bytes())
log = str(home / "Library/Logs/brain-sync.log")
job.update(
    ProgramArguments=[str(root / "bin/brain"), "sync"],
    WorkingDirectory=str(root),
    StandardOutPath=log,
    StandardErrorPath=log,
)
with (home / "Library/LaunchAgents" / name).open("xb") as output:
    plistlib.dump(job, output)
PY
agent="gui/$(id -u)"
plist="$HOME/Library/LaunchAgents/com.vladilen.brain-sync.plist"
plutil -lint "$plist"
launchctl bootstrap "$agent" "$plist"
launchctl kickstart "$agent/com.vladilen.brain-sync"
launchctl print "$agent/com.vladilen.brain-sync"
menubar/build.sh
```

Запустите `~/Applications/BrainBar.app`. Задание запускается в `:00`, `:15`, `:30` и `:45`.
Журнал находится в `~/Library/Logs/brain-sync.log`. BrainBar использует тот же агент для
команды «Синхронизировать сейчас». Для чтения базы из клиентов зарегистрируйте MCP.

```sh
codex mcp add second_brain -- "$HOME/brain/bin/brain" mcp
claude mcp add --transport stdio --scope user second_brain -- "$HOME/brain/bin/brain" mcp
```

Для карточек можно выбрать локальный Ollama через штатную настройку модели.
Проверьте выбранную модель на отдельной базе и укажите разрешённые источники
пересказа в `config.json`. Для импортированного архива действует
`sources.legacy.summarize: false` по умолчанию.

## Резервная копия и проверка восстановления

`backup` копирует рабочую базу через SQLite Backup API, включая данные из WAL. Команды
проверяют целостность SQLite и индекс FTS5, публикуют один файл с правами владельца
и требуют свободное имя назначения.

```sh
umask 077
mkdir -p "$HOME/brain-backups"
snapshot="$HOME/brain-backups/brain-$(date +%Y%m%d-%H%M%S).sqlite3"
"$HOME/brain/bin/brain" backup "$snapshot"
trial="$(mktemp -d /private/tmp/brain-restore.XXXXXXXX)"
"$HOME/brain/bin/brain" restore "$snapshot" "$trial/brain.db"
BRAIN_DB="$trial/brain.db" "$HOME/brain/bin/brain" project
BRAIN_DB="$trial/brain.db" "$HOME/brain/bin/brain" dashboard --open
BRAIN_DB="$trial/brain.db" "$HOME/brain/bin/brain" mcp <<'JSON'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"restore-check","version":"1.0"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"project","arguments":{}}}
JSON
```

Проверьте поиск по известному запросу с `BRAIN_DB="$trial/brain.db"`, откройте найденную
запись и сверьте исходную ссылку. Копия содержит индекс и историю коннекторов. Конфигурацию,
исходные ZIP-экспорты и доступ к Keychain при переносе на другой Mac подготовьте отдельно.

## Обновление и откат

Для установки из Git-клона обновляйте чистую рабочую ветку через `git pull --ff-only`.
Сделайте проверенную копию базы и дождитесь окончания прогона перед остановкой агента.
Если рабочая папка установлена из `git archive`, подготовьте новую версию из вашего клона
в отдельной папке. Следующие команды используют путь к клону в переменной `checkout`.

```sh
(
set -e
git -C "$checkout" fetch origin codex/macos-local-install
next="$(mktemp -d "$HOME/.brain-update.XXXXXXXX")"
git -C "$checkout" archive FETCH_HEAD | tar -xf - -C "$next"
agent="gui/$(id -u)"
plist="$HOME/Library/LaunchAgents/com.vladilen.brain-sync.plist"
launchctl bootout "$agent/com.vladilen.brain-sync"
cp -p "$HOME/brain/config.json" "$next/config.json"
"$HOME/brain/bin/brain" backup "$next/data/brain.db"
if [ -d "$HOME/brain/inbox" ]; then ditto "$HOME/brain/inbox" "$next/inbox"; fi
for helper in zstd zstd.cjs; do
    if [ -f "$HOME/brain/bin/$helper" ]; then cp -p "$HOME/brain/bin/$helper" "$next/bin/$helper"; fi
done
previous="$HOME/.brain-before-update-$(date +%Y%m%d-%H%M%S)"
test ! -e "$previous"
mv "$HOME/brain" "$previous"
if ! mv "$next" "$HOME/brain"; then mv "$previous" "$HOME/brain"; exit 1; fi
launchctl bootstrap "$agent" "$plist"
launchctl kickstart "$agent/com.vladilen.brain-sync"
printf 'Предыдущая установка: %s\n' "$previous"
)
```

При обновлении кода BrainBar пересоберите его через `~/brain/menubar/build.sh`.
Для отката укажите в `previous` путь, который напечатан после обновления.

```sh
(
set -e
test -d "$previous/data"
agent="gui/$(id -u)"
plist="$HOME/Library/LaunchAgents/com.vladilen.brain-sync.plist"
"$HOME/brain/bin/brain" backup "$HOME/brain-backups/before-rollback-$(date +%Y%m%d-%H%M%S).sqlite3"
launchctl bootout "$agent/com.vladilen.brain-sync"
current="$HOME/.brain-before-rollback-$(date +%Y%m%d-%H%M%S)"
test ! -e "$current"
mv "$HOME/brain" "$current"
if ! mv "$previous" "$HOME/brain"; then mv "$current" "$HOME/brain"; exit 1; fi
launchctl bootstrap "$agent" "$plist"
launchctl kickstart "$agent/com.vladilen.brain-sync"
)
```

Проверьте журнал, панель и MCP в новой сессии. Для замены рабочей базы сначала восстановите
снимок в отдельную папку. Затем остановите агент и клиентов, сохраните прежнюю папку
`data` и установите проверенный файл как `data/brain.db`. Запустите агент и заново соберите
панель.
