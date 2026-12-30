import AppKit
import WebKit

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
    @objc func showBriefing() { briefing.show() }

    static func main() {
        let args = CommandLine.arguments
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
        let settings = NSMenuItem(title:"Подсказки…",action:#selector(showBriefing),keyEquivalent:",")
        settings.target = self
        menu.items.first?.submenu?.insertItem(settings,at:0)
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
            if result == .alertFirstButtonReturn { self.start() } else { NSApp.terminate(nil) }
        }
    }

    func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if (error as NSError).code != NSURLErrorCancelled { failed() }
    }

    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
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
