import Foundation
import EventKit

@main
struct AppleReader {
    static func fail(_ code: Int32) -> Never { exit(code) }
    static func main() async {
        guard CommandLine.arguments.count == 2 else { fail(64) }
        let mode = CommandLine.arguments[1]
        guard mode == "Calendar" else { fail(64) }
        let store = EKEventStore()
        let dates = ISO8601DateFormatter()
        func iso(_ date: Date?) -> String? { date.map { dates.string(from: $0) } }
        func base(_ item: EKCalendarItem) -> [String: Any] {
            var row: [String: Any] = ["id": item.calendarItemIdentifier, "group": item.calendar.title,
                                      "title": item.title ?? "", "body": item.notes ?? ""]
            row["updated"] = iso(item.lastModifiedDate ?? item.creationDate)
            row["started"] = iso(item.creationDate)
            return row
        }
        var rows = [[String: Any]]()
        do {
            guard try await store.requestFullAccessToEvents() else { fail(77) }
            let now = Date()
            let predicate = store.predicateForEvents(withStart: now.addingTimeInterval(-730*86400),
                end: now.addingTimeInterval(366*86400), calendars: nil)
            for event in store.events(matching: predicate) {
                var row = base(event)
                if event.hasRecurrenceRules || event.isDetached {
                    row["id"] = event.calendarItemIdentifier + "/" + dates.string(from: event.occurrenceDate ?? event.startDate)
                }
                row["started"] = iso(event.startDate)
                row["end"] = iso(event.endDate)
                row["allDay"] = event.isAllDay
                row["status"] = [EKEventStatus.confirmed:"confirmed", .tentative:"tentative", .canceled:"cancelled"][event.status]
                rows.append(row)
            }
            FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: rows))
        } catch {
            let status = EKEventStore.authorizationStatus(for: .event)
            fail(status == .denied || status == .restricted ? 77 : 74)
        }
    }
}
