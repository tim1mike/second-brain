import AppKit

struct SourceSummary {
    let key: String
    let name: String
    let records: Int
    let cards: Int
    let error: String?

    var appearance: SourceAppearance {
        switch key {
        case "codex": return .init("terminal", .systemIndigo, type: "ИИ", developer: "OpenAI")
        case "chatgpt": return .init("bubble.left.and.bubble.right", .systemGreen, type: "ИИ", developer: "OpenAI")
        case "claude_code": return .init("sparkles", .systemOrange, type: "ИИ")
        case "kimi": return .init("moon.stars", .systemIndigo, type: "ИИ")
        case "github": return .init("chevron.left.forwardslash.chevron.right", .labelColor, type: "Разработка")
        case "gmail": return .init("envelope", .systemRed, type: "Почта", developer: "Google")
        case "yandex_mail": return .init("envelope", .systemOrange, type: "Почта")
        case "youtube": return .init("play.rectangle.fill", .systemRed, type: "Медиа", developer: "Google")
        case "spotify": return .init("music.note", .systemGreen, type: "Медиа")
        case "telegram": return .init("paperplane.fill", .systemBlue, type: "Общение")
        case "dropbox": return .init("folder", .systemBlue, type: "Документы и файлы")
        case "notion": return .init("doc.text", .labelColor, type: "Документы и файлы")
        case "legacy": return .init("archivebox", .systemBrown, type: "Документы и файлы")
        case "apple_calendar": return .init("calendar", .systemRed, developer: "Apple")
        case "apple_reminders": return .init("checklist", .systemBlue, developer: "Apple")
        case "apple_notes": return .init("note.text", .systemOrange, type: "Документы и файлы", developer: "Apple")
        case "apple_journal": return .init("book.closed", .systemPurple, type: "Документы и файлы", developer: "Apple")
        default: return .init("tray", .secondaryLabelColor)
        }
    }
}

struct SourceAppearance {
    let symbol: String
    let color: NSColor
    let type: String?
    let developer: String?

    init(_ symbol: String, _ color: NSColor, type: String? = nil, developer: String? = nil) {
        self.symbol = symbol
        self.color = color
        self.type = type
        self.developer = developer
    }
}

struct SourceGroup {
    let title: String?
    let rows: [SourceSummary]
}

func sourceGroups(_ rows: [SourceSummary]) -> [SourceGroup] {
    var groups: [SourceGroup] = []
    var remaining = rows

    // Раздел появляется только для двух и более строк. Внутри сохраняем порядок реестра.
    let criteria: [(SourceSummary) -> String?] = [{ $0.appearance.developer }, { $0.appearance.type }]
    for groupName in criteria {
        var seen = Set<String>()
        for row in remaining {
            guard let name = groupName(row), seen.insert(name).inserted else { continue }
            let members = remaining.filter { groupName($0) == name }
            guard members.count >= 2 else { continue }
            groups.append(SourceGroup(title: name, rows: members))
            remaining.removeAll { groupName($0) == name }
        }
    }
    if !remaining.isEmpty {
        groups.append(SourceGroup(title: groups.isEmpty ? nil : "Другие источники", rows: remaining))
    }
    return groups
}

struct MenuSummary {
    let headline: String
    let symbol: String
    let color: NSColor
    let counts: String
    let timing: String
    let detail: String
    let fraction: Double?
}

/// Только информация. Все действия остаются обычными пунктами NSMenu:
/// со штатным выделением, клавиатурной навигацией и VoiceOver.
class MenuInfoView: NSView {
    override var isFlipped: Bool { true }

    @discardableResult
    func label(_ text: String, x: CGFloat, y: CGFloat, width: CGFloat,
               size: CGFloat = 12, weight: NSFont.Weight = .regular,
               color: NSColor = .labelColor, alignment: NSTextAlignment = .left) -> NSTextField {
        let field = NSTextField(labelWithString: text)
        field.frame = NSRect(x: x, y: y, width: width, height: 20)
        field.font = .systemFont(ofSize: size, weight: weight)
        field.textColor = color
        field.alignment = alignment
        field.lineBreakMode = .byTruncatingTail
        field.toolTip = text
        addSubview(field)
        return field
    }

    @discardableResult
    func symbol(_ name: String, x: CGFloat, y: CGFloat, color: NSColor, fallback: String? = nil) -> NSImageView {
        let image = NSImageView(frame: NSRect(x: x, y: y, width: 16, height: 16))
        image.image = NSImage(systemSymbolName: name, accessibilityDescription: nil)
            ?? fallback.flatMap { NSImage(systemSymbolName: $0, accessibilityDescription: nil) }
        image.contentTintColor = color
        image.setAccessibilityElement(false) // Смысл значка уже написан рядом.
        addSubview(image)
        return image
    }
}

final class SummaryView: MenuInfoView {
    init(_ summary: MenuSummary) {
        super.init(frame: NSRect(x: 0, y: 0, width: 328, height: 128))
        update(summary)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    func update(_ summary: MenuSummary) {
        subviews.forEach { $0.removeFromSuperview() }
        label("Второй мозг", x: 18, y: 10, width: 292, size: 14, weight: .semibold)
        symbol(summary.symbol, x: 18, y: 39, color: summary.color)
        label(summary.headline, x: 42, y: 36, width: 268, size: 13, weight: .medium)
        label(summary.counts, x: 18, y: 64, width: 292, size: 13)
        label(summary.timing, x: 18, y: 86, width: 292, size: 11, color: .secondaryLabelColor)

        var height: CGFloat = 116
        if !summary.detail.isEmpty {
            let detail = label(summary.detail, x: 18, y: 108, width: 292, size: 11,
                               color: .secondaryLabelColor)
            detail.maximumNumberOfLines = 2
            detail.lineBreakMode = .byWordWrapping
            detail.frame.size.height = 32
            height = 146
        }
        if let fraction = summary.fraction {
            let progress = NSProgressIndicator(frame: NSRect(x: 18, y: height - 4, width: 292, height: 6))
            progress.style = .bar
            progress.isIndeterminate = false
            progress.minValue = 0
            progress.maxValue = 1
            progress.doubleValue = max(0, min(1, fraction))
            progress.setAccessibilityLabel("Готовность карточек")
            addSubview(progress)
            height += 12
        }
        frame.size.height = height
    }
}

final class SourcesView: MenuInfoView {
    init(_ groups: [SourceGroup]) {
        super.init(frame: NSRect(x: 0, y: 0, width: 368, height: 0))
        label("Источник", x: 18, y: 10, width: 178, size: 11, color: .secondaryLabelColor)
        label("Записи", x: 202, y: 10, width: 62, size: 11, color: .secondaryLabelColor, alignment: .right)
        label("Карточки", x: 278, y: 10, width: 72, size: 11, color: .secondaryLabelColor, alignment: .right)
        var y: CGFloat = 34
        for group in groups {
            if let title = group.title {
                label(title, x: 18, y: y, width: 332, size: 11, weight: .semibold, color: .secondaryLabelColor)
                y += 23
            }
            for row in group.rows {
                addRow(row, y: y)
                y += 26
            }
            y += 5
        }
        label("Карточка — краткое содержание записи для поиска.", x: 18,
              y: y + 4, width: 332, size: 10, color: .secondaryLabelColor)
        frame.size.height = y + 28
    }

    private func addRow(_ row: SourceSummary, y: CGFloat) {
        let appearance = row.appearance
        symbol(appearance.symbol, x: 18, y: y + 2, color: appearance.color, fallback: "tray")
        let name = label(row.name, x: 42, y: y, width: row.error == nil ? 156 : 134, size: 13)
        if let error = row.error {
            name.toolTip = "\(row.name)\n\(error)"
            name.setAccessibilityLabel("\(row.name). Ошибка синхронизации. \(error)")
            let warning = symbol("exclamationmark.triangle.fill", x: 180, y: y + 2, color: .systemOrange)
            warning.toolTip = error
        }
        let records = label(row.records.formatted(), x: 202, y: y, width: 62, size: 13, alignment: .right)
        records.font = .monospacedDigitSystemFont(ofSize: 13, weight: .medium)
        let cards = label(row.cards.formatted(), x: 278, y: y, width: 72, size: 13,
                          color: row.cards < row.records ? .secondaryLabelColor : .labelColor,
                          alignment: .right)
        cards.font = .monospacedDigitSystemFont(ofSize: 13, weight: .regular)
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
}
