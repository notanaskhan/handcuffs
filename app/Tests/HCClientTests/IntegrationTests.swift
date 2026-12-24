import Foundation
import HCProtocol
import Testing

@testable import HCClient

/// integrations (ADR 0085): `IntegrationTools` over a fake store (no EventKit or Contacts): permission asked
/// only when first needed, spans in local days, the judged-facts re-check before a move or delete, one event
/// per delete with its undo record, caps and cleaned text, join links.
final class FakeStore: IntegrationStore, @unchecked Sendable {
    var accessState: StoreAccess = .granted
    var grant = true
    var asked = 0
    var items: [StoreEvent] = []
    var todo: [StoreReminder] = []
    var people: [StoreContact] = []
    var deleted: [String] = []
    var moved: [(String, Date, Date)] = []
    var completed: [String] = []
    var asks: [(Date, Date)] = []
    var readOnlyLists: Set<String> = []
    var onAsk: (@Sendable () -> Void)?

    func access(_ capability: IntegrationCapability) -> StoreAccess { accessState }
    func requestAccess(_ capability: IntegrationCapability) async -> Bool {
        asked += 1
        onAsk?()
        accessState = grant ? .granted : .denied
        return grant
    }
    func events(from start: Date, to end: Date) -> [StoreEvent] {
        asks.append((start, end))
        return items.filter { $0.start < end && $0.end > start }
    }
    func event(id: String) -> StoreEvent? { items.first { $0.id == id } }
    func create(_ event: NewEvent) -> Result<StoreEvent, StoreFailure> {
        let made = StoreEvent(id: "NEW@1", title: event.title, start: event.start, end: event.end)
        items.append(made)
        return .success(made)
    }
    func move(id: String, start: Date, end: Date, still: (StoreEvent) -> Bool) -> Result<
        StoreEvent, StoreFailure
    > {
        guard var e = event(id: id) else { return .failure(.notFound) }
        guard still(e) else { return .failure(.stale) }
        moved.append((id, start, end))
        e.start = start
        e.end = end
        return .success(e)
    }
    func delete(id: String, still: (StoreEvent) -> Bool) -> Result<StoreEvent, StoreFailure> {
        guard let e = event(id: id) else { return .failure(.notFound) }
        guard still(e) else { return .failure(.stale) }
        deleted.append(id)
        items.removeAll { $0.id == id }
        return .success(e)
    }
    func reminders(list: String?) async -> [StoreReminder] { todo.filter { list == nil || $0.list == list } }
    func reminder(id: String) -> StoreReminder? { todo.first { $0.id == id } }
    func createReminder(title: String, due: Date?, list: String?) -> Result<String, StoreFailure> {
        readOnlyLists.contains(list ?? "") ? .failure(.readOnly) : .success("R9")
    }
    func complete(reminder id: String, still: (StoreReminder) -> Bool) -> Result<Void, StoreFailure> {
        guard let item = reminder(id: id) else { return .failure(.notFound) }
        guard still(item) else { return .failure(.stale) }
        completed.append(id)
        return .success(())
    }
    func contacts(matching name: String) -> [StoreContact] { people }
}

struct IntegrationTests {
    static var utc: Calendar {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "UTC")!
        return c
    }
    static let text = IntegrationText(calendar: utc)
    static func at(_ minute: String) -> Date { text.date(minute)! }
    static let noon = at("2026-12-25T12:00")

    func tools(_ store: FakeStore) -> IntegrationTools {
        IntegrationTools(store: store, calendar: Self.utc, now: { Self.noon })
    }

    func args(
        _ cap: IntegrationCapability = .calendar, _ op: IntegrationOp,
        _ fill: (inout IntegrationArgs) -> Void = { _ in }
    )
        -> IntegrationArgs
    {
        var a = IntegrationArgs(capability: cap, op: op)
        fill(&a)
        return a
    }

    func review(attendees: Bool = false) -> StoreEvent {
        StoreEvent(
            id: "E1@1767020400", title: "Design\u{202E} review", start: Self.at("2026-12-25T15:00"),
            end: Self.at("2026-12-25T16:00"), calendar: "Work", hasAttendees: attendees,
            notes: "Join: https://meet.example.com/abc-def). Thanks")
    }

    @Test func minutesRoundTripAndRejectNonDates() {
        #expect(Self.text.minute(Self.at("2026-12-25T15:00")) == "2026-12-25T15:00")
        #expect(Self.text.date("2026-02-30T10:00") == nil && Self.text.date("2026-12-25 15:00") == nil)
        #expect(Self.text.date("２026-12-25T15:00") == nil)
    }

    @Test func accessIsAskedOnlyWhenUndeterminedAndDeniedIsNoAccess() async {
        let store = FakeStore()
        store.accessState = .undetermined
        let got = await tools(store).run(args(.calendar, .list) { $0.span = .today }) { nil }
        #expect(store.asked == 1 && (try? got.get()) != nil)
        _ = await tools(store).run(args(.calendar, .list) { $0.span = .today }) { nil }
        #expect(store.asked == 1)
        store.accessState = .denied
        let refused = await tools(store).run(args(.calendar, .list) { $0.span = .today }) { nil }
        #expect(refused == .failure(.noAccess) && store.asked == 1)
        let fresh = FakeStore()
        fresh.accessState = .undetermined
        fresh.grant = false
        #expect(
            await tools(fresh).run(args(.contacts, .resolve) { $0.name = "Sam" }) { nil }
                == .failure(.noAccess))
    }

    @Test func aStopAfterThePromptChangesNothing() async {
        let store = FakeStore()
        store.items = [review()]
        let got = await tools(store).run(
            args(.calendar, .delete) {
                $0.id = "E1@1767020400"
                $0.judged = IntegrationJudged(
                    hasAttendees: false, start: "2026-12-25T15:00", end: "2026-12-25T16:00")
            }
        ) { .stopped }
        #expect(got == .failure(.stopped) && store.deleted.isEmpty)
    }

    @Test func todayIsTheLocalDayAndEventsComeBackCleanWithTheirJoinLink() async throws {
        let store = FakeStore()
        store.items = [review(attendees: true)]
        let got = try await tools(store).run(args(.calendar, .list) { $0.span = .today }) { nil }.get()
        #expect(
            store.asks.first?.0 == Self.at("2026-12-25T00:00")
                && store.asks.first?.1 == Self.at("2026-12-26T00:00"))
        let e = try #require(got.events?.first)
        #expect(e.title == "Design review" && e.hasAttendees && e.start == "2026-12-25T15:00")
        #expect(e.joinLink == "https://meet.example.com/abc-def" && got.more == 0)
        _ = await tools(store).run(args(.calendar, .list) { $0.span = .thisWeek }) { nil }
        #expect(store.asks.last?.1 == Self.at("2027-01-01T00:00"))
    }

    @Test func listsAreCapped() async throws {
        let store = FakeStore()
        store.items = (0..<60).map { i in
            StoreEvent(
                id: "E\(i)@1", title: "e\(i)", start: Self.at("2026-12-25T13:00"),
                end: Self.at("2026-12-25T14:00"))
        }
        let got = try await tools(store).run(args(.calendar, .list) { $0.span = .today }) { nil }.get()
        #expect(got.events?.count == 50 && got.more == 10)
    }

    @Test func aMoveChecksTheJudgedFactsFirstAndKeepsTheTimesBefore() async throws {
        let store = FakeStore()
        store.items = [review(attendees: true)]
        func move(_ attendees: Bool, _ start: String) -> IntegrationArgs {
            args(.calendar, .move) {
                $0.id = "E1@1767020400"
                $0.start = "2026-12-25T16:00"
                $0.end = "2026-12-25T17:00"
                $0.judged = IntegrationJudged(hasAttendees: attendees, start: start, end: "2026-12-25T16:00")
            }
        }
        #expect(await tools(store).run(move(false, "2026-12-25T15:00")) { nil } == .failure(.stale))
        #expect(await tools(store).run(move(true, "2026-12-25T14:00")) { nil } == .failure(.stale))
        var unjudged = move(true, "2026-12-25T15:00")
        unjudged.judged = nil
        #expect(await tools(store).run(unjudged) { nil } == .failure(.stale) && store.moved.isEmpty)
        let got = try await tools(store).run(move(true, "2026-12-25T15:00")) { nil }.get()
        #expect(store.moved.count == 1 && got.item?.start == "2026-12-25T16:00")
        #expect(
            got.undo
                == IntegrationUndo(
                    op: .moved, id: "E1@1767020400", start: "2026-12-25T15:00", end: "2026-12-25T16:00"))
    }

    @Test func aDeleteIsOneEventWithItsUndoRecordAndAMissingOneIsNotFound() async throws {
        let store = FakeStore()
        store.items = [review()]
        let judged = IntegrationJudged(
            hasAttendees: false, start: "2026-12-25T15:00", end: "2026-12-25T16:00")
        let one = args(.calendar, .delete) {
            $0.id = "E1@1767020400"
            $0.judged = judged
        }
        let got = try await tools(store).run(one) { nil }.get()
        #expect(
            store.deleted == ["E1@1767020400"] && got.undo?.op == .deleted
                && got.undo?.event?.title == "Design review")
        #expect(await tools(store).run(one) { nil } == .failure(.notFound))
        #expect(
            await tools(store).run(args(.calendar, .stat) { $0.id = "nope@1" }) { nil } == .failure(.notFound)
        )
    }

    @Test func remindersFilterByDueAndContactsAreCapped() async throws {
        let store = FakeStore()
        store.todo = [
            StoreReminder(id: "R1", title: "late", due: Self.at("2026-12-24T09:00"), list: "Home"),
            StoreReminder(id: "R2", title: "tonight", due: Self.at("2026-12-25T20:00"), list: "Home"),
            StoreReminder(id: "R3", title: "someday", due: nil, list: "Home"),
        ]
        let overdue = try await tools(store).run(args(.reminders, .list) { $0.span = .overdue }) { nil }.get()
        #expect(overdue.reminders?.map(\.id) == ["R1"])
        let today = try await tools(store).run(args(.reminders, .list) { $0.span = .today }) { nil }.get()
        #expect(today.reminders?.map(\.id) == ["R1", "R2"])
        let all = try await tools(store).run(args(.reminders, .list) { $0.span = .all }) { nil }.get()
        #expect(all.reminders?.map(\.id) == ["R1", "R2", "R3"])
        let unjudged = await tools(store).run(args(.reminders, .complete) { $0.id = "R2" }) { nil }
        #expect(unjudged == .failure(.stale) && store.completed.isEmpty)
        let stat = try await tools(store).run(args(.reminders, .stat) { $0.id = "R2" }) { nil }.get()
        #expect(stat.reminders?.first?.list == "Home" && stat.reminders?.first?.due == "2026-12-25T20:00")
        let done = try await tools(store).run(
            args(.reminders, .complete) {
                $0.id = "R2"
                $0.judged = IntegrationJudged(
                    hasAttendees: false, start: "2026-12-25T20:00", end: nil, collection: "Home")
            }
        ) { nil }.get()
        #expect(store.completed == ["R2"] && done.undo?.op == .completed)
        store.people = (0..<8).map {
            StoreContact(name: "Sam \($0)", emails: Array(repeating: "s@x.io", count: 9), phones: [])
        }
        let found = try await tools(store).run(args(.contacts, .resolve) { $0.name = "Sam" }) { nil }.get()
        #expect(found.contacts?.count == 5 && found.contacts?.first?.emails.count == 5)
    }

    @Test func aReadOnlyListIsOffLimitsAndAMovedToDoIsStale() async {
        let store = FakeStore()
        store.readOnlyLists = ["Shared"]
        let made = await tools(store).run(
            args(.reminders, .create) {
                $0.title = "x"
                $0.collection = "Shared"
            }
        ) { nil }
        #expect(made == .failure(.offLimits))
        store.todo = [StoreReminder(id: "R1", title: "a", due: nil, list: "Family", writable: false)]
        let judged = IntegrationJudged(hasAttendees: false, start: nil, end: nil, collection: "Family")
        let refused = await tools(store).run(
            args(.reminders, .complete) {
                $0.id = "R1"
                $0.judged = judged
            }
        ) { nil }
        #expect(refused == .failure(.offLimits) && store.completed.isEmpty)
        store.todo = [StoreReminder(id: "R1", title: "a", due: nil, list: "Elsewhere")]
        let moved = await tools(store).run(
            args(.reminders, .complete) {
                $0.id = "R1"
                $0.judged = judged
            }
        ) { nil }
        #expect(moved == .failure(.stale) && store.completed.isEmpty)
    }

    @Test func aRepeatingEventSaysSo() async throws {
        let store = FakeStore()
        var weekly = review()
        weekly.repeats = true
        store.items = [weekly]
        let got = try await tools(store).run(args(.calendar, .list) { $0.span = .today }) { nil }.get()
        #expect(got.events?.first?.repeats == true)
    }
}
