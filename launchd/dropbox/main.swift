import AppKit
import Darwin

let home = FileManager.default.homeDirectoryForCurrentUser
let brain = home.appendingPathComponent("brain", isDirectory: true)
let dropbox = home.appendingPathComponent("Library/CloudStorage/Dropbox", isDirectory: true)
let label = "com.vladilen.brain-sync"

func launch(_ executable: String, _ arguments: [String], environment: [String: String]? = nil) throws -> Int32 {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: executable)
    process.arguments = arguments
    process.environment = environment
    try process.run()
    process.waitUntilExit()
    return process.terminationStatus
}

func verifyDropboxAccess() throws {
    _ = try FileManager.default.contentsOfDirectory(atPath: dropbox.path)
}

func scheduledSync() throws -> Int32 {
    var environment = ProcessInfo.processInfo.environment
    environment["PATH"] = brain.appendingPathComponent("bin").path + ":" + (environment["PATH"] ?? "/usr/bin:/bin")
    let main = "import sys; sys.path.insert(0, sys.argv.pop(1)); from brain.cli import main; sys.exit(main())"
    return try launch("/usr/bin/python3", ["-c", main, brain.path, "sync"], environment: environment)
}

switch CommandLine.arguments.dropFirst().first {
case "--scheduled-sync":
    do { exit(try scheduledSync()) }
    catch {
        fputs("Second Brain: \(error.localizedDescription)\n", stderr)
        exit(1)
    }
case "--probe":
    do { try verifyDropboxAccess() }
    catch {
        fputs("Dropbox: \(error.localizedDescription)\n", stderr)
        exit(1)
    }
default:
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    app.activate(ignoringOtherApps: true)
    let alert = NSAlert()
    do {
        try verifyDropboxAccess()
        let status = try launch("/bin/launchctl", ["kickstart", "gui/\(getuid())/\(label)"])
        alert.messageText = "Доступ к Dropbox разрешён"
        alert.informativeText = status == 0 ? "Second Brain запустил синхронизацию." :
            "Second Brain сможет проверить Dropbox при следующем запуске по расписанию."
    } catch {
        alert.messageText = "Для синхронизации нужен доступ к Dropbox"
        alert.informativeText = "Разреши Second Brain Dropbox доступ к Dropbox в «Системные настройки → Конфиденциальность и безопасность → Файлы и папки» и открой приложение снова."
        alert.alertStyle = .warning
    }
    alert.runModal()
}
