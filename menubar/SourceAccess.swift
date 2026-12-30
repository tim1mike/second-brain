import AppKit

struct AccessSource {
    let id: String
    let title: String
    let icon: String
    let hint: String
    enum Route { case calendar, automation, folder, inbox, form, github, spotify }
    let route: Route

    init(_ id: String, _ title: String, _ icon: String, _ hint: String, _ route: Route) {
        self.id = id
        self.title = title
        self.icon = icon
        self.hint = hint
        self.route = route
    }

    static let all: [AccessSource] = [
        .init("apple_calendar", "Apple Calendar", "calendar", "", .calendar),
        .init("apple_notes", "Apple Notes", "note.text", "Разреши управление «Заметками».\nПриложение только читает записи.", .automation),
        .init("apple_reminders", "Apple Reminders", "checklist", "Разреши управление «Напоминаниями» для чтения задач.", .automation),
        .init("apple_journal", "Apple Journal", "book", "Экспортируй записи из Journal.\nПоложи ZIP в папку импорта.", .inbox),
        .init("dropbox", "Dropbox", "folder", "Выбери папку с документами Dropbox, доступными офлайн.", .folder),
        .init("claude_code", "Claude Code", "folder", "Выбери папку projects с историей Claude Code.", .folder),
        .init("codex", "Codex", "folder", "Выбери sessions или archived_sessions в папке .codex.", .folder),
        .init("kimi", "Kimi", "folder", "Выбери папку с сеансами Kimi.", .folder),
        .init("chatgpt_export", "ChatGPT", "archivebox", "Экспортируй данные ChatGPT.\nПоложи ZIP в папку импорта.", .inbox),
        .init("github", "GitHub", "terminal", "Для нового входа выполни в Терминале\ngh auth login", .github),
        .init("gmail", "Gmail", "envelope", "Введи адрес и пароль приложения Google.", .form),
        .init("yandex_mail", "Яндекс Почта", "envelope", "Включи IMAP и создай пароль приложения для почты.", .form),
        .init("notion", "Notion", "doc.text", "Добавь токен Notion с доступом к нужным страницам.", .form),
        .init("youtube", "YouTube", "play.rectangle", "Укажи канал и ключ YouTube Data API v3.", .form),
        .init("telegram", "Telegram", "paperplane", "Укажи публичные каналы. Вход не нужен.", .form),
        .init("spotify", "Spotify", "music.note", "Подтверди вход в Spotify или импортируй архив Account data.", .spotify)
    ]
}

extension Desktop {
    func accessMenu() -> NSMenuItem {
        let item = NSMenuItem(title: "Доступ к источникам", action: nil, keyEquivalent: "")
        let menu = NSMenu()
        for source in AccessSource.all {
            let entry = menu.addItem(withTitle: source.title, action: #selector(selectAccess(_:)), keyEquivalent: "")
            entry.target = self
            entry.representedObject = source.id
            entry.image = NSImage(systemSymbolName: source.icon, accessibilityDescription: nil)
        }
        item.submenu = menu
        return item
    }

    @objc func selectAccess(_ sender: NSMenuItem) {
        if let id = sender.representedObject as? String { openAccess(id) }
    }

    func openAccess(_ id: String) {
        guard let source = AccessSource.all.first(where: { $0.id == id }) else { return }
        guard !working else { guide?.makeKeyAndOrderFront(nil); return }
        awaitingSettings = false
        onAccessReturn = nil
        guideTitle = source.title
        if source.route == .calendar { calendarAccess(); return }
        let check = { [weak self] in self?.probe(source) }
        let next: String
        switch source.route {
        case .folder: next = "Добавить папку"
        case .inbox: next = "Открыть папку"
        case .form: next = "Настроить"
        case .spotify: next = "Подключить"
        case .github: next = "Скопировать команду"
        default: next = "Запросить доступ"
        }
        step(source.icon, source.title, source.hint, next,
             alternate: source.route == .automation ? nil : "Проверить",
             other: { check() }) { [weak self] in
            guard let self else { return }
            switch source.route {
            case .calendar: self.calendarAccess()
            case .automation: self.probe(source)
            case .folder:
                let picker = NSOpenPanel()
                picker.canChooseFiles = false
                picker.canChooseDirectories = true
                picker.showsHiddenFiles = true
                picker.prompt = "Добавить"
                picker.message = "Добавить папку в источники «" + source.title + "»"
                if picker.runModal() == .OK, let folder = picker.url {
                    self.probe(source, folder: folder.path)
                }
            case .inbox: self.inbox(source)
            case .spotify: self.spotify(source)
            case .form: self.showSourceForm(source)
            case .github:
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString("gh auth login", forType: .string)
                self.step("terminal", "Команда скопирована", "Выполни её в Терминале и заверши вход.", "Проверить") { check() }
            }
        }
    }

    func showSourceForm(_ source: AccessSource) {
        guide?.close()
        showWindow()
        // The identifier comes exclusively from AccessSource.all.
        web.evaluateJavaScript("""
        (() => {
          location.hash = '#setup';
          const focus = () => {
            const row = document.querySelector('[data-src="\(source.id)"]');
            if (!row) return false;
            row.querySelector('.su-src-head button.btn')?.click();
            row.scrollIntoView({block:'center'});
            row.querySelector('input, [role=switch]')?.focus({preventScroll:true});
            return true;
          };
          if (focus()) return;
          const observer = new MutationObserver(() => { if (focus()) observer.disconnect(); });
          observer.observe(document.body, {childList:true,subtree:true});
          setTimeout(() => observer.disconnect(), 15000);
        })()
        """)
    }

    func runAccess(_ arguments: [String], completion: @escaping (Int32) -> Void) {
        guard !working else { return }
        working = true
        step("arrow.triangle.2.circlepath", guideTitle, "Проверяю доступ…")
        let task = Process()
        task.executableURL = Bundle.main.resourceURL!.appendingPathComponent("bin/brain")
        task.arguments = arguments
        task.standardOutput = FileHandle.nullDevice
        task.standardError = FileHandle.nullDevice
        task.terminationHandler = { finished in
            DispatchQueue.main.async { self.working = false; completion(finished.terminationStatus) }
        }
        do { try task.run() } catch { working = false; completion(1) }
    }

    func inbox(_ source: AccessSource) {
        runAccess(["source-access", source.id, "--inbox"]) { [weak self] code in
            guard let self else { return }
            if code != 0 { self.retry(source, "Не удалось открыть папку импорта."); return }
            self.step("archivebox", source.title, "Помести архив в открытую папку.", "Проверить") { [weak self] in self?.probe(source) }
        }
    }

    func spotify(_ source: AccessSource) {
        let prompt = NSAlert()
        prompt.messageText = "Spotify"
        prompt.informativeText = "Введи Client ID из Spotify Dashboard. После входа источник включится."
        let field = NSTextField(frame: NSMakeRect(0, 0, 300, 24))
        field.placeholderString = "Client ID"
        prompt.accessoryView = field
        prompt.addButton(withTitle: "Войти")
        prompt.addButton(withTitle: "Импорт ZIP")
        prompt.addButton(withTitle: "Отмена")
        switch prompt.runModal() {
        case .alertFirstButtonReturn:
            let id = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !id.isEmpty, id.allSatisfy({ $0.isLetter || $0.isNumber }) else { retry(source, "Проверь Client ID."); return }
            runAccess(["spotify-auth", id]) { [weak self] code in
                if code == 0 { self?.probe(source) } else { self?.retry(source, "Вход не завершён. Проверь Client ID.") }
            }
        case .alertSecondButtonReturn: inbox(source)
        default: break
        }
    }

    func retry(_ source: AccessSource, _ hint: String) {
        step("exclamationmark.circle", source.title, hint, "К настройке") { [weak self] in self?.openAccess(source.id) }
    }

    func probe(_ source: AccessSource, folder: String? = nil) {
        let args = ["source-access", source.id] + (folder.map { ["--folder", $0] } ?? [])
        runAccess(args) { [weak self] code in
            guard let self else { return }
            switch code {
            case 0:
                self.step("checkmark.circle", "Доступ есть", source.title, "Обновить сейчас", alternate: "Готово",
                          other: { [weak self] in self?.guide?.close() }) { [weak self] in self?.syncSource(source.id) }
            case 3:
                self.step("checkmark.circle", "Доступ есть", "Включи источник в настройках.", "К источнику") { [weak self] in self?.showSourceForm(source) }
            case 77:
                let automation = source.route == .automation
                let pane = automation ? "Automation" : "FilesAndFolders"
                let hint = automation ? "Включи \(source.title) для Second Brain в «Автоматизации»." : "Разреши Second Brain читать выбранную папку."
                self.step("switch.2", "Нет доступа", hint, "Открыть настройки") { [weak self] in
                    guard let self, let url = URL(string:"x-apple.systempreferences:com.apple.preference.security?Privacy_" + pane) else { return }
                    self.onAccessReturn = { [weak self] in self?.probe(source, folder: folder) }
                    self.step("lock.open", source.title, "Вернись после изменения доступа.", "Проверить") { [weak self] in
                        self?.onAccessReturn = nil
                        self?.probe(source, folder: folder)
                    }
                    NSWorkspace.shared.open(url)
                }
            default:
                let hint: String
                switch source.route {
                case .folder: hint = "Проверь папку и наличие доступных файлов."
                case .inbox: hint = "Подходящий экспорт не найден."
                case .automation: hint = "Открой приложение и повтори проверку."
                default: hint = "Проверь подключение и данные для входа."
                }
                self.retry(source, hint)
            }
        }
    }
}
