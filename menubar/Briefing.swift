import AppKit
import SwiftUI
import UserNotifications

struct BriefOptions: Codable, Equatable {
    var mode = "off"
    var minute = 600
    var days = Set(1...7)
    var topics: Set<String> = ["tasks", "calendar", "sync"]
    var privateText = true
    static var calendar: Calendar {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "Europe/Moscow")!
        return cal
    }
    func slot(_ date: Date) -> String? {
        guard (0..<1440).contains(minute) else { return nil }
        let cal = Self.calendar
        let today = cal.startOfDay(for: date).addingTimeInterval(Double(minute * 60))
        let scheduled = date < today ? cal.date(byAdding: .day, value: -1, to: today)! : today
        let c = cal.dateComponents([.year,.month,.day,.weekday], from: scheduled)
        let elapsed = date.timeIntervalSince(scheduled)
        guard mode != "off", !topics.isEmpty, days.contains(c.weekday!), (0..<3600).contains(elapsed) else { return nil }
        return "\(c.year!)-\(c.month!)-\(c.day!)"
    }
}

final class Briefing: NSObject, ObservableObject, UNUserNotificationCenterDelegate {
    @Published var options = BriefOptions()
    @Published var preview = ""
    @Published var status = ""
    private var panel: NSWindow?
    private var timer: Timer?
    private var pending = false
    private let defaults = UserDefaults.standard
    private let center = UNUserNotificationCenter.current()
    private var saved = BriefOptions()
    func start() {
        if let raw = defaults.data(forKey:"daily.options"),
           let value = try? JSONDecoder().decode(BriefOptions.self, from:raw) { saved = value; options = value }
        center.delegate = self
        timer = Timer.scheduledTimer(withTimeInterval: 45, repeats:true) { [weak self] _ in self?.tick() }
        tick()
    }
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner,.list])
    }
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler completionHandler: @escaping () -> Void) {
        DispatchQueue.main.async { self.show(); self.preview = self.defaults.string(forKey:"daily.last") ?? "" }
        completionHandler()
    }
    func show() {
        if panel == nil {
            let view = NSHostingController(rootView: BriefSettings(model:self))
            let win = NSWindow(contentViewController:view)
            win.title = "Подсказки Second Brain"
            win.styleMask = [.titled,.closable,.miniaturizable]
            win.isReleasedWhenClosed = false
            win.center()
            panel = win
        }
        panel?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps:true)
    }
    func save() {
        let choice = options
        func persist() {
            self.defaults.set(try? JSONEncoder().encode(choice),forKey:"daily.options")
            self.saved = choice
            self.status = choice.mode == "off" ? "Уведомления выключены" : "Сохранено · время московское"
            self.tick()
        }
        if choice.mode == "off" {
            center.removePendingNotificationRequests(withIdentifiers:["daily"])
            persist()
            return
        }
        center.requestAuthorization(options:[.alert]) { allowed, _ in
            DispatchQueue.main.async {
                guard self.options == choice else { return }
                if allowed { persist() }
                else { self.status = "Нет доступа. System Settings → Notifications → Second Brain" }
            }
        }
    }
    func read(_ choice: BriefOptions, completion:@escaping (String?) -> Void) {
        DispatchQueue.global(qos:.utility).async {
            let proc = Process(), pipe = Pipe()
            proc.executableURL = URL(fileURLWithPath:"/usr/bin/python3")
            proc.currentDirectoryURL = Bundle.main.resourceURL
            let path = supportDir + "/data"
            proc.arguments = ["-I","-B","-c","import sys,os;sys.path.insert(0,os.getcwd());from brain.prompts_daily import main;main()",
                              choice.mode == "off" ? "daily" : choice.mode,choice.topics.sorted().joined(separator:","),path]
            proc.standardOutput = pipe
            var result:String?
            do {
                try proc.run()
                let data = pipe.fileHandleForReading.readDataToEndOfFile()
                proc.waitUntilExit()
                if proc.terminationStatus == 0 { result = String(decoding:data,as:UTF8.self).trimmingCharacters(in:.whitespacesAndNewlines) }
            } catch {}
            let text = result
            DispatchQueue.main.async { completion(text) }
        }
    }
    func example() {
        let choice = options
        preview = "Проверяю данные…"
        read(choice) { text in
            guard choice == self.options else { return }
            self.preview = text.map { $0.isEmpty ? "Сейчас нет подходящих подсказок." : $0 } ?? "Не удалось прочитать базу Second Brain."
        }
    }
    private func tick() {
        let choice = saved
        guard let day = choice.slot(Date()), defaults.string(forKey:"daily.day") != day, !pending else { return }
        pending = true
        read(choice) { text in
            self.pending = false
            guard choice == self.saved, let text = text, choice.slot(Date()) == day else { return }
            if text.isEmpty || (choice.mode == "important" && text == self.defaults.string(forKey:"daily.last")) {
                self.defaults.set(day,forKey:"daily.day")
                if text.isEmpty { self.defaults.removeObject(forKey:"daily.last") }
                return
            }
            let content = UNMutableNotificationContent()
            content.title = "Second Brain"
            content.body = choice.privateText ? "Есть подсказки. Нажми, чтобы прочитать." : text
            self.pending = true
            self.center.add(UNNotificationRequest(identifier:"daily",content:content,trigger:nil)) { error in
                DispatchQueue.main.async {
                    self.pending = false
                    if error == nil {
                        self.defaults.set(day,forKey:"daily.day")
                        self.defaults.set(text,forKey:"daily.last")
                    } else { self.status = "Не удалось доставить уведомление" }
                }
            }
        }
    }
}

struct BriefSettings: View {
    @ObservedObject var model: Briefing
    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            Text("Проактивная помощь").font(.title2.bold())
            Picker("Режим",selection:$model.options.mode) {
                Text("Без уведомлений").tag("off")
                Text("Только важное").tag("important")
                Text("Краткий план").tag("daily")
            }.pickerStyle(.segmented).labelsHidden().accessibilityLabel("Режим подсказок")
            Text(model.options.mode == "important" ? "Сроки, препятствия и пересечения. Без повторов одинаковой сводки." : "До трех подсказок. В режиме без уведомлений доступен только просмотр.")
                .foregroundStyle(.secondary).font(.callout)
            HStack {
                DatePicker("Время · МСК",selection:Binding(get:{
                    BriefOptions.calendar.startOfDay(for:Date()).addingTimeInterval(Double(model.options.minute*60))
                },set:{ date in
                    let c=BriefOptions.calendar.dateComponents([.hour,.minute],from:date)
                    model.options.minute=c.hour!*60+c.minute!
                }),displayedComponents:.hourAndMinute).environment(\.timeZone,BriefOptions.calendar.timeZone)
                Spacer()
                ForEach(0..<7,id:\.self) { i in
                    let day=(i+1)%7+1
                    Toggle(["Пн","Вт","Ср","Чт","Пт","Сб","Вс"][i],isOn:Binding(get:{model.options.days.contains(day)},set:{
                        if $0 { model.options.days.insert(day) } else { model.options.days.remove(day) }
                    })).toggleStyle(.button)
                }
            }.disabled(model.options.mode == "off").opacity(model.options.mode == "off" ? 0.55 : 1)
            Divider()
            Text("Что учитывать").font(.headline)
            ForEach(["tasks","calendar","sync","streams"],id:\.self) { key in
                Toggle(["tasks":"Задачи и напоминания","calendar":"Календарь и пересечения","sync":"Сбои синхронизации","streams":"Свежий отчет Twitch · в кратком плане"][key]!,isOn:Binding(get:{ model.options.topics.contains(key) },set:{
                    if $0 { model.options.topics.insert(key) } else { model.options.topics.remove(key) }
                })).disabled(key == "streams" && model.options.mode == "important")
            }
            Toggle("Скрывать содержание в уведомлении",isOn:$model.options.privateText)
            Text(model.options.mode == "off" ? "Расписание отключено. Выбранные дни и время не используются." : "Доставка при открытом приложении в течение часа с выбранного времени.").font(.callout).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            ScrollView {
                Text(model.preview.isEmpty ? "Предпросмотр покажет сводку без отправки уведомления." : model.preview)
                    .frame(maxWidth:.infinity,alignment:.leading).textSelection(.enabled)
            }.frame(height:78).padding(10).background(.quaternary,in:RoundedRectangle(cornerRadius:8))
            Text(model.status).font(.callout).foregroundStyle(.secondary)
            HStack {
                Button("Предпросмотр") { model.example() }.disabled(model.options.topics.isEmpty)
                Spacer()
                Button("Сохранить") { model.save() }.keyboardShortcut(.defaultAction)
                    .disabled(model.options.mode != "off" && (model.options.days.isEmpty || model.options.topics.isEmpty || (model.options.mode == "important" && model.options.topics == ["streams"])))
            }
        }.padding(22).frame(width:570).onChange(of:model.options) { model.status="Есть несохраненные изменения"; model.preview="" }
    }
}
