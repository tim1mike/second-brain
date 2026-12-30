# Установка второго мозга — для Claude Code и Codex

Ты помогаешь человеку поставить второй мозг на его Mac. Сделай так:

1. Проверь, что это macOS: `uname -s` выводит `Darwin`. Если нет — скажи, что пока поддерживается только macOS, и остановись.
2. Выполни одну команду:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/tim1mike/second-brain/main/install.sh | sh
   ```

   Если установщик просит Command Line Tools — попроси человека выполнить `xcode-select --install`,
   дождаться конца установки и скажи, что запустишь команду снова.
3. Открой Second Brain из «Программ» и пройди настройку в приложении.
4. Когда человек скажет, что закончил, выполни команду из шага «Подключить к нейронкам» для своей программы:

   ```bash
   claude mcp add -s user brain -- "$HOME/Applications/Second Brain.app/Contents/Resources/bin/brain" mcp
   ```

   (для Codex — `codex mcp add brain -- "$HOME/Applications/Second Brain.app/Contents/Resources/bin/brain" mcp`) и попроси перезапустить программу.

Правила:

- **Никогда не проси ключи, пароли и токены в чате** и не вводи их сам: ни ключ модели, ни пароли приложений
  почты, ни токены Notion и YouTube. Они вводятся только на экране «Настройка» и уходят в связку ключей macOS.
  Если человек прислал секрет в чат — не используй его и предложи отозвать и создать новый.
- Не правь `~/Library/Application Support/Second Brain/config.json` руками и не клади секреты командой `security` — для этого есть панель.
- Не ставь в `~/Documents`, `~/Desktop` или `~/Downloads`: macOS не пускает туда фоновую синхронизацию.
- Обновление потом — `brain update`, удаление — по разделу «Обновление и удаление» в README.
