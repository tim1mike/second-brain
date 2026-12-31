import AppKit
import WebKit
import EventKit
import SwiftUI

@main
final class Desktop: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKScriptMessageHandler {
    let bar = BrainBar()
    let window = NSWindow(contentRect: NSMakeRect(0, 0, 1180, 780),
                          styleMask: [.titled, .closable, .resizable, .miniaturizable],
                          backing: .buffered, defer: false)
    let web = WKWebView()
    var server: Process?
    var port: Int?
    lazy var briefing = Briefing()
    private var updater: Process?
    private let updates = NSMenuItem()
    private let daily = NSMenuItem()
    private var support: URL {
        FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/Second Brain")
    }

    private func configureUpdates(_ menu: NSMenu) {
        updates.title = "Проверить обновления…"
        updates.target = self
        updates.action = #selector(checkUpdates)
        daily.title = "Проверять при запуске раз в день"
        daily.target = self
        daily.action = #selector(toggleUpdateChecks)
        daily.state = UserDefaults.standard.bool(forKey: "updates.daily") ? .on : .off
        menu.insertItem(updates, at: 1)
        menu.insertItem(daily, at: 2)
        let failed = support.appendingPathComponent("update-failed")
        if FileManager.default.fileExists(atPath: failed.path) {
            try? FileManager.default.removeItem(at: failed)
            DispatchQueue.main.async {
                self.updateNotice("Обновление не завершено", "Проверь версию в меню «О Second Brain». Резервная копия сохранена в Application Support/Second Brain/recovery.")
            }
        } else if daily.state == .on && !CommandLine.arguments.contains("--update-ticket") &&
                    Date().timeIntervalSince1970 - UserDefaults.standard.double(forKey: "updates.checked") >= 86400 {
            DispatchQueue.main.asyncAfter(deadline: .now() + 8) { self.runUpdate(["check"], quiet: true) }
        }
    }

    @objc private func toggleUpdateChecks() {
        daily.state = daily.state == .on ? .off : .on
        UserDefaults.standard.set(daily.state == .on, forKey: "updates.daily")
    }

    private func updateNotice(_ title: String, _ detail: String) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        alert.addButton(withTitle: "Закрыть")
        alert.runModal()
    }

    @objc private func checkUpdates() { runUpdate(["check"], quiet: false) }

    private func runUpdate(_ args: [String], quiet: Bool) {
        guard updater == nil, !quiet || daily.state == .on else { return }
        let process = Process()
        let pipe = Pipe()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        process.arguments = ["-IB", Bundle.main.resourceURL!.appendingPathComponent("brain/updater.py").path] + args
        process.currentDirectoryURL = FileManager.default.homeDirectoryForCurrentUser
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = pipe
        process.standardError = FileHandle.nullDevice
        updater = process
        updates.title = args[0] == "install" ? "Загрузка и проверка обновления…" : "Проверка GitHub…"
        updates.action = nil
        do { try process.run() } catch {
            updateResponse("error launch", quiet: quiet)
            return
        }
        DispatchQueue.global(qos: .utility).async {
            let bytes = pipe.fileHandleForReading.availableData
            let answer = String(decoding: bytes, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            DispatchQueue.main.async { self.updateResponse(answer, quiet: quiet) }
        }
    }

    private func updateResponse(_ answer: String, quiet: Bool) {
        updater = nil
        updates.title = "Проверить обновления…"
        updates.action = #selector(checkUpdates)
        if answer == "ready" {
            NSApp.terminate(nil)
            return
        }
        let fields = answer.components(separatedBy: " ")
        let current = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?"
        if answer == "current" || fields.first == "available" {
            UserDefaults.standard.set(Date().timeIntervalSince1970, forKey: "updates.checked")
        }
        if answer == "current" {
            if !quiet { updateNotice("Новых релизов нет", "Установлена версия \(current). Источник обновлений: GitHub Releases.") }
        } else if fields.count == 3 && fields[0] == "available" {
            let prompt = NSAlert()
            prompt.messageText = "Доступна версия \(fields[1])"
            prompt.informativeText = "Установлена \(current). Сохрани изменения перед перезапуском. Приложение загрузит релиз из GitHub, проверит его и создаст резервную копию программы."
            prompt.addButton(withTitle: "Установить и перезапустить")
            prompt.addButton(withTitle: "Позже").keyEquivalent = "\u{1b}"
            if prompt.runModal() == .alertFirstButtonReturn {
                runUpdate(["install", fields[1], fields[2]], quiet: false)
            }
        } else if !quiet {
            let detail: String
            switch answer {
            case "error busy": detail = "Идет синхронизация. Повтори после ее завершения."
            case "error location": detail = "Открой Second Brain из папки Applications своего пользователя."
            case "error network": detail = "Проверь подключение к GitHub. Для закрытого репозитория нужен доступ через GitHub CLI."
            case "error changed": detail = "Релиз изменился. Проверь обновления еще раз."
            default: detail = "Не удалось проверить или подготовить пакет. Текущая версия сохранена."
            }
            updateNotice("Обновление не выполнено", detail)
        }
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if let process = updater, process.isRunning {
            updateNotice("Выполняется проверка обновления", "Дождись завершения операции перед выходом.")
            return .terminateCancel
        }
        return .terminateNow
    }

    func webView(_ view: WKWebView, didFinish navigation: WKNavigation!) {
        let args = CommandLine.arguments
        guard args.count == 3, args[1] == "--update-ticket",
              args[2].range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil,
              view.url?.host == "127.0.0.1", port != nil, view.url?.port == port else { return }
        confirmStartup(args[2], attempts: 70)
    }

    private func confirmStartup(_ ticket: String, attempts: Int) {
        guard attempts > 0, server?.isRunning == true, web.url?.host == "127.0.0.1", web.url?.port == port else { return }
        web.evaluateJavaScript("!!document.querySelector('#root h1') && !document.querySelector('#root .su-error')") { value, _ in
            if value as? Bool == true {
                let file = self.support.appendingPathComponent("ready-" + ticket)
                try? String(ProcessInfo.processInfo.processIdentifier).write(to: file, atomically: true, encoding: .utf8)
            } else {
                DispatchQueue.main.asyncAfter(deadline: .now() + 1) {
                    self.confirmStartup(ticket, attempts: attempts - 1)
                }
            }
        }
    }

    @objc func showBuildInfo() {
        let bundle = Bundle.main
        let version = bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?"
        let build = bundle.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?"
        let info = "Second Brain \(version) · Build \(build)"
        let alert = NSAlert()
        alert.messageText = info
        alert.informativeText = bundle.bundlePath
        alert.addButton(withTitle: "Закрыть")
        alert.addButton(withTitle: "Скопировать версию")
        if alert.runModal() == .alertSecondButtonReturn {
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(info, forType: .string)
        }
    }
    @objc func openPreferences() {
        showWindow()
        if web.url?.fragment != "setup" {
            web.evaluateJavaScript("location.hash = 'setup'")
        }
    }
    @objc func goBackPage() { if web.canGoBack { web.goBack() } }
    @objc func goNextPage() { if web.canGoForward { web.goForward() } }
    @objc func showBriefing() { briefing.show() }

    static func main() {
        let args = CommandLine.arguments
        if args.dropFirst().first == "--read-calendar" {
            AppleReader.read(EKEventStore())
            return
        }
        if args.dropFirst().first == "--scheduled-sync" {
            let tool = Bundle.main.resourceURL!.appendingPathComponent("bin/brain").path
            let process = Process()
            process.executableURL = URL(fileURLWithPath: tool)
            process.arguments = ["sync"] + Array(args.dropFirst(2))
            do { try process.run() } catch { fputs("Sync launch failed: \(error)\n",stderr); exit(1) }
            process.waitUntilExit()
            exit(process.terminationStatus)
        }
        let app = NSApplication.shared
        if args.contains("--dump") {
            let bar = BrainBar()
            if let i = args.firstIndex(of: "--status"), i+1 < args.count { bar.inputPath = args[i+1] }
            bar.dump()
            return
        }
        if let other = NSRunningApplication.runningApplications(withBundleIdentifier: "local.brain.desktop")
            .first(where: { $0.processIdentifier != getpid() && $0.activationPolicy == .regular }) {
            other.activate(options: [])
            return
        }
        let delegate = Desktop()
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let menu = NSMenu()
        for (title, actions) in [
            ("Second Brain", [("Завершить Second Brain", "terminate:", "q")]),
            ("Переход", [("Назад", "goBackPage", "["), ("Вперед", "goNextPage", "]")]),
            ("Файл", [("Закрыть окно", "performClose:", "w"), ("Обновить", "reload:", "r")]),
            ("Правка", [("Отменить", "undo:", "z"), ("Вырезать", "cut:", "x"),
                       ("Копировать", "copy:", "c"), ("Вставить", "paste:", "v"),
                       ("Выбрать всё", "selectAll:", "a")])] {
            let sub = NSMenu(title: title)
            menu.addItem(withTitle: title, action: nil, keyEquivalent: "").submenu = sub
            for (label, selector, key) in actions {
                sub.addItem(withTitle: label, action: NSSelectorFromString(selector), keyEquivalent: key)
            }
        }
        let settings = NSMenuItem(title:"Настройки…",action:#selector(openPreferences),keyEquivalent:",")
        let tips = NSMenuItem(title:"Подсказки…",action:#selector(showBriefing),keyEquivalent:"")
        tips.target = self
        menu.items.first?.submenu?.insertItem(tips,at:0)
        let about = NSMenuItem(title:"О Second Brain",action:#selector(showBuildInfo),keyEquivalent:"")
        about.target = self
        menu.items.first?.submenu?.insertItem(about,at:0)
        settings.target = self
        menu.items.first?.submenu?.insertItem(settings,at:0)
        menu.items.first?.submenu?.insertItem(accessMenu(), at: 1)
        if let appMenu = menu.items.first?.submenu { configureUpdates(appMenu) }
        NSApp.mainMenu = menu
        briefing.start()
        window.title = "Second Brain"
        window.isReleasedWhenClosed = false
        window.center()
        window.setFrameAutosaveName("SecondBrain")
        web.navigationDelegate = self
        web.allowsBackForwardNavigationGestures = true
        window.contentView = web
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        bar.showDashboard = { [weak self] in self?.showWindow() }
        bar.start()
        installStorage()
        start()
        if CommandLine.arguments.contains("--calendar-setup") { calendarAccess() }
    }

    var guideTitle = "Apple Calendar"
    var onAccessReturn: (() -> Void)?
    var guide: NSPanel?
    var awaitingSettings = false
    var working = false

    func step(_ symbol: String, _ title: String, _ hint: String,
              _ label: String? = nil, action: (() -> Void)? = nil) {
        step(symbol, title, hint, label, alternate: nil, other: {}, action: action)
    }

    func step(_ symbol: String, _ title: String, _ hint: String,
              _ label: String?, alternate: String?,
              other: @escaping () -> Void, action: (() -> Void)?) {
        let panel = guide ?? NSPanel(contentRect: NSMakeRect(0, 0, 380, 244),
            styleMask: [.titled, .closable, .fullSizeContentView], backing: .buffered, defer: false)
        panel.title = guideTitle
        panel.titleVisibility = .hidden
        panel.titlebarAppearsTransparent = true
        panel.isReleasedWhenClosed = false
        panel.hidesOnDeactivate = false
        panel.standardWindowButton(.closeButton)?.isEnabled = !working
        panel.contentView = NSHostingView(rootView: VStack(spacing: 13) {
            Image(systemName: symbol).font(.system(size: 36, weight: .light))
                .foregroundColor(.accentColor).accessibilityHidden(true)
            Text(title).font(.title2.bold())
            Text(hint).foregroundColor(.secondary).multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            if let label = label {
                HStack {
                    if let alternate { Button(alternate) { other() }.controlSize(.large) }
                    Button(label) { action?() }.buttonStyle(.borderedProminent)
                    .controlSize(.large).keyboardShortcut(.defaultAction)
                }
            } else {
                ProgressView().controlSize(.small)
            }
        }.padding(24).frame(width: 380, height: 244))
        if !panel.isVisible { panel.center() }
        guide = panel
        panel.makeKeyAndOrderFront(nil)
    }

    func applicationDidBecomeActive(_ notification: Notification) {
        if let resume = onAccessReturn {
            onAccessReturn = nil
            if guide?.isVisible == true { resume() }
        }
        if awaitingSettings {
            awaitingSettings = false
            if guide?.isVisible == true { checkCalendar() }
        }
    }

    @objc func calendarAccess() {
        if working { guide?.makeKeyAndOrderFront(nil); return }
        if AppleReader.canRead {
            step("calendar.badge.checkmark", "Доступ уже есть", "Можно обновить события в базе.", "Обновить календарь") { [weak self] in self?.syncSource("apple_calendar") }
        } else { checkCalendar() }
    }

    private func checkCalendar() {
        if working { return }
        if AppleReader.canRead { syncSource("apple_calendar"); return }
        let status = EKEventStore.authorizationStatus(for: .event)
        if status == .restricted {
            step("lock", "Доступ ограничен", "Проверь ограничения «Экранного времени» или обратись к администратору.", "Закрыть") { [weak self] in self?.guide?.close() }
        } else if status == .denied {
            calendarSettings()
        } else {
            var hint = "В окне macOS нажми «Разрешить». События попадут в локальную базу."
            if #available(macOS 14, *) {
                hint = "Выбери «Полный доступ» (Full Access).\nSecond Brain только читает события."
            }
            step("calendar", "Подключить календарь", hint, "Запросить доступ") { [weak self] in self?.requestCalendar() }
        }
    }

    private func calendarSettings() {
        step("switch.2", "Разреши чтение событий", "Second Brain → Options → Full Access.\nВернись сюда для проверки.", "Открыть настройки") { [weak self] in
            guard let self, let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Calendars") else { return }
            self.awaitingSettings = true
            self.step("calendar", "Проверка доступа", "Включи полный доступ для Second Brain.", "Проверить") { [weak self] in self?.checkCalendar() }
            if !NSWorkspace.shared.open(url) { self.awaitingSettings = false; self.calendarSettings() }
        }
    }

    private func requestCalendar() {
        guard !working else { return }
        working = true
        step("calendar", "Запрос отправлен", "Подтверди доступ в окне macOS.")
        Task { @MainActor in
            let store = EKEventStore()
            do {
                if #available(macOS 14, *) {
                    _ = try await store.requestFullAccessToEvents()
                } else {
                    _ = try await store.requestAccess(to: .event)
                }
                working = false
                if #available(macOS 14, *), EKEventStore.authorizationStatus(for: .event) == .writeOnly {
                    calendarSettings()
                } else { checkCalendar() }
            } catch {
                working = false
                step("exclamationmark.circle", "Запрос не выполнен", error.localizedDescription, "Повторить") { [weak self] in self?.checkCalendar() }
            }
        }
    }

    func syncSource(_ id: String) {
        guard !working else { return }
        working = true
        step("arrow.triangle.2.circlepath", "Доступ есть", "Обновляю " + guideTitle + "…")
        let process = Process()
        process.executableURL = Bundle.main.resourceURL!.appendingPathComponent("bin/brain")
        process.arguments = ["sync", "--source", id, "--no-summarize", "--strict-source"]
        process.terminationHandler = { task in
            DispatchQueue.main.async {
                self.working = false
                if task.terminationStatus == 0 {
                    if self.web.url?.fragment != "setup" { self.web.reload() }
                    self.step("checkmark.circle", self.guideTitle, "Источник обновлён.", "Готово") { [weak self] in self?.guide?.close() }
                } else {
                    let busy = task.terminationStatus == 75
                    self.step("clock", "Доступ есть", busy ? "Уже идёт синхронизация. Повтори после её завершения." : "Проверь ошибку в разделе «База».", "Повторить") { [weak self] in self?.openAccess(id) }
                }
            }
        }
        do { try process.run() } catch {
            working = false
            step("exclamationmark.circle", "Сбой обновления", error.localizedDescription, "Повторить") { [weak self] in self?.openAccess(id) }
        }
    }

    func showWindow() {
        window.deminiaturize(nil)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showWindow()
        return true
    }

    // The loopback port changes on launch. Persist only these UI preferences.
    let keys = ["brain.theme", "brain.graph.v2"]
    func installStorage() {
        let controller = web.configuration.userContentController
        controller.add(self, name: "savePreference")
        var saved = [String:String]()
        for key in keys { saved[key] = UserDefaults.standard.string(forKey: key) }
        let json = String(decoding: try! JSONEncoder().encode(saved), as: UTF8.self)
        let script = """
        if (location.hostname === '127.0.0.1') {
            for (const [k,v] of Object.entries(\(json))) localStorage.setItem(k,v);
            const put = Storage.prototype.setItem;
            Storage.prototype.setItem = function(k,v) {
                put.call(this,k,v);
                if (this === localStorage && ['brain.theme','brain.graph.v2'].includes(k))
                    webkit.messageHandlers.savePreference.postMessage([k,String(v)]);
            };
        }
        """
        controller.addUserScript(WKUserScript(source: "window.secondBrainAccess = true", injectionTime: .atDocumentStart, forMainFrameOnly: true))
        controller.addUserScript(WKUserScript(source: script, injectionTime: .atDocumentStart, forMainFrameOnly: true))
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, message.frameInfo.securityOrigin.host == "127.0.0.1",
              message.frameInfo.securityOrigin.port == port, let pair = message.body as? [String],
              pair.count == 2, keys.contains(pair[0]), pair[1].utf8.count < 1000000 else { return }
        UserDefaults.standard.set(pair[1], forKey: pair[0])
    }

    func start() {
        web.loadHTMLString("<body style='background:#19191b;color:white;font:16px system-ui;display:grid;place-items:center'>Открываю Second Brain…</body>", baseURL: nil)
        let process = Process()
        if let old = server, old.isRunning { old.terminate() }
        server = process
        let root = Bundle.main.resourceURL!.path
        process.executableURL = URL(fileURLWithPath: root + "/bin/brain")
        process.arguments = ["serve"]
        process.environment = ProcessInfo.processInfo.environment.merging(["BRAIN_DESKTOP":"1"]) { _, new in new }
        let pipe = Pipe()
        process.standardOutput = pipe
        do { try process.run() } catch { failed(); return }
        DispatchQueue.global().async {
            var data = Data()
            let input = pipe.fileHandleForReading
            while true {
                let chunk = input.availableData
                if chunk.isEmpty { break }
                data.append(chunk)
                while let end = data.firstIndex(of: 10) {
                    let line = String(decoding: data[..<end], as: UTF8.self)
                    data.removeSubrange(...end)
                    let label = "Dashboard: "
                    let prefix = label + "http://127.0.0.1:"
                    if line.hasPrefix(prefix), let url = URL(string: String(line.dropFirst(label.count))), url.port != nil {
                        DispatchQueue.main.async {
                            guard self.server === process else { return }
                            self.port = url.port
                            self.web.load(URLRequest(url: url))
                        }
                        return
                    }
                }
            }
            DispatchQueue.main.async { if self.server === process { self.failed() } }
        }
    }

    func failed() {
        guard window.attachedSheet == nil else { return }
        let alert = NSAlert()
        alert.messageText = "Не удалось подключиться к локальной базе Second Brain"
        alert.addButton(withTitle: "Повторить")
        alert.addButton(withTitle: "Закрыть")
        alert.beginSheetModal(for: window) { result in
            if result == NSApplication.ModalResponse.alertFirstButtonReturn { self.start() } else { NSApp.terminate(nil) }
        }
    }

    func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if (error as NSError).code != NSURLErrorCancelled { failed() }
    }

    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        if url.scheme == "secondbrain", (url.host == "access" || url.host == "briefing") {
            decisionHandler(.cancel)
            let origin = action.sourceFrame.securityOrigin
            if action.navigationType == .linkActivated, action.sourceFrame.isMainFrame,
               origin.host == "127.0.0.1", origin.port == port, port != nil { if url.host == "briefing" { showBriefing() } else { openAccess(url.lastPathComponent) } }
            return
        }
        if url.absoluteString == "about:blank" ||
            (url.scheme == "http" && url.host == "127.0.0.1" && url.port == port && port != nil) {
            decisionHandler(.allow)
        } else {
            decisionHandler(.cancel)
            if action.navigationType == .linkActivated && ["https", "http"].contains(url.scheme ?? "") {
                NSWorkspace.shared.open(url)
            }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationWillTerminate(_ notification: Notification) {
        if let process = server, process.isRunning { process.terminate() }
    }
}
