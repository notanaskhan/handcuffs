import Foundation
import HCProtocol

/// integrations (ADR 0085, protocol v1.22): the `integration` member's effects behind the store seam. The macOS
/// permission is asked only when first needed (an `.undetermined` store prompts once; denied is `no_access`),
/// then the latch, Live and the task fence are re-read before any change. A move or delete re-reads the event
/// right before the change and refuses `stale` when the facts the gate judged (attendees, start, end) differ.
/// Results are capped (50 events, 100 to-dos, 5 contacts with 5 emails and 5 phones each) and their text
/// cleaned; nothing is logged.
public struct IntegrationTools: Sendable {
    public typealias Held = @Sendable () -> InputReason?
    public typealias Outcome = Result<IntegrationOutcome, InputReason>
    public static let eventsMax = 50
    public static let remindersMax = 100
    public static let contactsMax = 5
    public static let addressesMax = 5

    let store: any IntegrationStore
    let text: IntegrationText
    let now: @Sendable () -> Date

    public init(
        store: any IntegrationStore, calendar: Calendar = .current,
        now: @escaping @Sendable () -> Date = Date.init
    ) {
        self.store = store
        self.text = IntegrationText(calendar: calendar)
        self.now = now
    }

    public func run(_ args: IntegrationArgs, held: Held) async -> Outcome {
        switch store.access(args.capability) {
        case .denied: return .failure(.noAccess)
        case .undetermined:
            guard await store.requestAccess(args.capability) else { return .failure(.noAccess) }
        case .granted: break
        }
        if let refusal = held() { return .failure(refusal) }  // the prompt may have taken a while
        switch (args.capability, args.op) {
        case (.calendar, .list): return listEvents(args)
        case (.calendar, .stat):
            guard let id = args.id, let found = store.event(id: id) else { return .failure(.notFound) }
            guard let item = wire(found) else { return .failure(.failed) }
            return .success(IntegrationOutcome(item: item))
        case (.calendar, .create): return createEvent(args)
        case (.calendar, .move), (.calendar, .delete): return change(args, held: held)
        case (.reminders, .list): return await listReminders(args)
        case (.reminders, .create):
            guard let title = args.title else { return .failure(.unsupported) }
            let due = args.due.flatMap(text.date)
            if args.due != nil, due == nil { return .failure(.unsupported) }
            return store.createReminder(title: title, due: due, list: args.collection).mapError(Self.reason)
                .map { IntegrationOutcome(undo: IntegrationUndo(op: .created, id: $0)) }
        case (.reminders, .stat): return statReminder(args)
        case (.reminders, .complete): return complete(args, held: held)
        case (.contacts, .resolve):
            guard let name = args.name else { return .failure(.unsupported) }
            return .success(IntegrationOutcome(contacts: contacts(name)))
        default: return .failure(.unsupported)
        }
    }

    static func reason(_ failure: StoreFailure) -> InputReason {
        switch failure {
        case .notFound: return .notFound
        case .readOnly: return .offLimits  // a read-only calendar or list
        case .stale: return .stale
        case .failed: return .failed
        }
    }

    /// The span as [start, end) in local days: today, tomorrow, this week (today and the 6 days after), or the
    /// brain's explicit range.
    func window(_ args: IntegrationArgs) -> (Date, Date)? {
        let day = text.calendar.startOfDay(for: now())
        func plus(_ days: Int, _ from: Date) -> Date? {
            text.calendar.date(byAdding: .day, value: days, to: from)
        }
        switch args.span {
        case .today?: return plus(1, day).map { (day, $0) }
        case .tomorrow?: return plus(1, day).flatMap { start in plus(1, start).map { (start, $0) } }
        case .thisWeek?: return plus(7, day).map { (day, $0) }
        case .range?:
            guard let start = text.date(args.start), let end = text.date(args.end), end > start else {
                return nil
            }
            return (start, end)
        default: return nil
        }
    }

    func listEvents(_ args: IntegrationArgs) -> Outcome {
        guard let (start, end) = window(args) else { return .failure(.unsupported) }
        let found = store.events(from: start, to: end).sorted { $0.start < $1.start }.compactMap(wire)
        let kept = Array(found.prefix(Self.eventsMax))
        return .success(IntegrationOutcome(events: kept, more: found.count - kept.count))
    }

    func createEvent(_ args: IntegrationArgs) -> Outcome {
        guard let title = args.title, let start = text.date(args.start), let end = text.date(args.end),
            end > start
        else { return .failure(.unsupported) }
        let new = NewEvent(
            title: title, start: start, end: end, calendar: args.collection, location: args.location,
            notes: args.notes)
        switch store.create(new) {
        case .failure(let why): return .failure(Self.reason(why))
        case .success(let made):
            guard let item = wire(made) else { return .failure(.failed) }
            return .success(IntegrationOutcome(item: item, undo: IntegrationUndo(op: .created, id: item.id)))
        }
    }

    /// A move or delete: the event re-read and checked against the judged facts, the latch re-read, then the
    /// one change. The undo record keeps the times before (move) or the event as it was (delete).
    func change(_ args: IntegrationArgs, held: Held) -> Outcome {
        guard let id = args.id, let judged = args.judged, judged.start != nil, judged.end != nil else {
            return .failure(.stale)
        }
        guard store.event(id: id) != nil else { return .failure(.notFound) }
        if let refusal = held() { return .failure(refusal) }
        // security pass: the judged facts are re-checked inside the store's critical section with the save
        let still: (StoreEvent) -> Bool = { current in
            current.hasAttendees == judged.hasAttendees && text.minute(current.start) == judged.start
                && text.minute(current.end) == judged.end
                && (judged.collection == nil
                    || IntegrationText.clean(current.calendar, max: 200) == judged.collection)
        }
        if args.op == .delete {
            switch store.delete(id: id, still: still) {
            case .failure(let why): return .failure(Self.reason(why))
            case .success(let gone):
                let snapshot = wire(gone)
                return .success(
                    IntegrationOutcome(undo: IntegrationUndo(op: .deleted, id: id, event: snapshot)))
            }
        }
        guard let start = text.date(args.start), let end = text.date(args.end), end > start else {
            return .failure(.unsupported)
        }
        switch store.move(id: id, start: start, end: end, still: still) {
        case .failure(let why): return .failure(Self.reason(why))
        case .success(let moved):
            let undo = IntegrationUndo(op: .moved, id: id, start: judged.start, end: judged.end)
            return .success(IntegrationOutcome(item: wire(moved), undo: undo))
        }
    }

    /// The read-only check before completing a to-do: the one to-do, its due time and its list.
    func statReminder(_ args: IntegrationArgs) -> Outcome {
        guard let id = args.id, let found = store.reminder(id: id), let item = wire(found) else {
            return .failure(.notFound)
        }
        return .success(IntegrationOutcome(reminders: [item]))
    }

    /// Completing a to-do: its list must allow changes; the judged due time and list are re-checked with the
    /// save.
    func complete(_ args: IntegrationArgs, held: Held) -> Outcome {
        guard let id = args.id, let judged = args.judged, judged.collection != nil else {
            return .failure(.stale)
        }
        guard let current = store.reminder(id: id) else { return .failure(.notFound) }
        if !current.writable { return .failure(.offLimits) }
        if let refusal = held() { return .failure(refusal) }
        let still: (StoreReminder) -> Bool = { item in
            item.due.map(text.minute) == judged.start
                && IntegrationText.clean(item.list, max: 200) == judged.collection
        }
        return store.complete(reminder: id, still: still).mapError(Self.reason)
            .map { IntegrationOutcome(undo: IntegrationUndo(op: .completed, id: id)) }
    }

    func wire(_ item: StoreReminder) -> IntegrationReminder? {
        guard IntegrationText.validID(item.id) else { return nil }
        return IntegrationReminder(
            id: item.id, title: IntegrationText.clean(item.title, max: 200) ?? "untitled",
            due: item.due.map(text.minute), list: IntegrationText.clean(item.list, max: 200), done: false)
    }

    func listReminders(_ args: IntegrationArgs) async -> Outcome {
        let current = now()
        let endOfToday = text.calendar.date(
            byAdding: .day, value: 1, to: text.calendar.startOfDay(for: current))
        let all = await store.reminders(list: args.collection)
        let picked = all.filter { item in
            switch args.span {
            case .today?: return item.due.map { $0 < (endOfToday ?? current) } ?? false
            case .overdue?: return item.due.map { $0 < current } ?? false
            default: return true
            }
        }
        let sorted = picked.sorted { ($0.due ?? .distantFuture) < ($1.due ?? .distantFuture) }
        let found: [IntegrationReminder] = sorted.compactMap(wire)
        let kept = Array(found.prefix(Self.remindersMax))
        return .success(IntegrationOutcome(reminders: kept, more: found.count - kept.count))
    }

    func contacts(_ name: String) -> [IntegrationContact] {
        store.contacts(matching: name).prefix(Self.contactsMax).map { person in
            IntegrationContact(
                name: IntegrationText.clean(person.name, max: 200) ?? "unnamed",
                emails: person.emails.prefix(Self.addressesMax).compactMap {
                    IntegrationText.clean($0, max: 254)
                },
                phones: person.phones.prefix(Self.addressesMax).compactMap {
                    IntegrationText.clean($0, max: 40)
                })
        }
    }

    /// The wire event, or nil when its id isn't one the wire takes.
    func wire(_ event: StoreEvent) -> IntegrationEvent? {
        guard IntegrationText.validID(event.id) else { return nil }
        return IntegrationEvent(
            id: event.id, title: IntegrationText.clean(event.title, max: 200) ?? "untitled",
            start: text.minute(event.start), end: text.minute(event.end), allDay: event.allDay,
            location: IntegrationText.clean(event.location, max: 200),
            calendar: IntegrationText.clean(event.calendar, max: 200), hasAttendees: event.hasAttendees,
            joinLink: IntegrationText.joinLink(event), repeats: event.repeats)
    }
}
