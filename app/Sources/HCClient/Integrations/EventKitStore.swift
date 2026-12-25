import Contacts
import EventKit
import Foundation
import HCProtocol

/// integrations (ADR 0085): the real provider behind `IntegrationStore`: EventKit for calendars and reminders,
/// Contacts for names (every account synced to this Mac). Compiled, never run by tests. Permission is asked
/// only from `requestAccess`, which `IntegrationTools` calls the first time a capability is needed.
///
/// An event's id is `eventIdentifier@occurrence` (whole seconds since 1970) so one occurrence of a repeating
/// event is found again; a move or delete changes that occurrence only (`EKSpan.thisEvent`), never the series,
/// never more than one event. EventKit can't add invitees, so nothing here does.
///
/// Apple docs and SDK headers (MacOSX27.3.sdk, checked 2026-12-25):
/// https://developer.apple.com/documentation/eventkit/ekeventstore/requestfullaccesstoevents(completion:)
/// https://developer.apple.com/documentation/eventkit/ekeventstore/requestfullaccesstoreminders(completion:)
/// https://developer.apple.com/documentation/eventkit/ekeventstore/authorizationstatus(for:)
/// https://developer.apple.com/documentation/eventkit/ekeventstore/predicateforevents(withstart:end:calendars:)
/// https://developer.apple.com/documentation/eventkit/ekeventstore/save(_:span:commit:)
/// https://developer.apple.com/documentation/eventkit/ekeventstore/remove(_:span:commit:)
/// https://developer.apple.com/documentation/eventkit/ekeventstore/fetchreminders(matching:completion:)
/// https://developer.apple.com/documentation/eventkit/ekevent (eventIdentifier, occurrenceDate, isAllDay)
/// https://developer.apple.com/documentation/eventkit/ekcalendaritem/hasattendees
/// https://developer.apple.com/documentation/contacts/cncontactstore/requestaccess(for:completionhandler:)
/// https://developer.apple.com/documentation/contacts/cncontact/predicateforcontacts(matchingname:)
public final class EventKitStore: IntegrationStore, @unchecked Sendable {
    private let events = EKEventStore()
    private let people = CNContactStore()
    private let lock = NSLock()
    static let occurrenceSearchDays = 31

    public init() {}

    public func access(_ capability: IntegrationCapability) -> StoreAccess {
        switch capability {
        case .calendar: return Self.access(EKEventStore.authorizationStatus(for: .event))
        case .reminders: return Self.access(EKEventStore.authorizationStatus(for: .reminder))
        case .contacts:
            switch CNContactStore.authorizationStatus(for: .contacts) {
            case .authorized: return .granted
            case .notDetermined: return .undetermined
            default: return .denied
            }
        }
    }

    static func access(_ status: EKAuthorizationStatus) -> StoreAccess {
        switch status {
        case .fullAccess: return .granted
        case .notDetermined: return .undetermined
        default: return .denied  // denied, restricted, write-only (it can't read)
        }
    }

    public func requestAccess(_ capability: IntegrationCapability) async -> Bool {
        switch capability {
        case .calendar: return (try? await events.requestFullAccessToEvents()) ?? false
        case .reminders: return (try? await events.requestFullAccessToReminders()) ?? false
        case .contacts: return (try? await people.requestAccess(for: .contacts)) ?? false
        }
    }

    private func locked<T>(_ body: () -> T) -> T {
        lock.lock()
        defer { lock.unlock() }
        return body()
    }

    static func id(_ event: EKEvent) -> String {
        let when = Int((event.occurrenceDate ?? event.startDate).timeIntervalSince1970)
        return "\(event.eventIdentifier ?? "")@\(when)"
    }

    static func store(_ event: EKEvent) -> StoreEvent {
        StoreEvent(
            id: id(event), title: event.title ?? "", start: event.startDate, end: event.endDate,
            allDay: event.isAllDay, location: event.location, calendar: event.calendar?.title,
            hasAttendees: notifies(event), url: event.url?.absoluteString, notes: event.notes,
            repeats: event.hasRecurrenceRules)
    }

    /// Security pass 2026-12-25: a change notifies others when the event has attendees, or when its organizer
    /// is someone else (a shared or delegated calendar). EventKit has no "this calendar is shared" fact, so a
    /// change to a shared calendar's own events (no attendees, the user as organizer) still reads as private.
    static func notifies(_ event: EKEvent) -> Bool {
        if event.hasAttendees { return true }
        if let organizer = event.organizer, !organizer.isCurrentUser { return true }
        return false
    }

    static func reminder(_ item: EKReminder) -> StoreReminder {
        StoreReminder(
            id: item.calendarItemIdentifier, title: item.title ?? "",
            due: item.dueDateComponents.flatMap { Calendar.current.date(from: $0) },
            list: item.calendar?.title,
            writable: item.calendar?.allowsContentModifications == true)
    }

    public func events(from start: Date, to end: Date) -> [StoreEvent] {
        locked {
            let predicate = events.predicateForEvents(withStart: start, end: end, calendars: nil)
            return events.events(matching: predicate).map(Self.store)
        }
    }

    /// The one occurrence the id names (or the event itself when it doesn't repeat).
    private func find(_ id: String) -> EKEvent? {
        guard let at = id.lastIndex(of: "@"), let seconds = Int(id[id.index(after: at)...]) else {
            return nil
        }
        let ident = String(id[..<at])
        guard let first = events.event(withIdentifier: ident) else { return nil }
        if !first.hasRecurrenceRules && Self.id(first) == id { return first }
        let around = Date(timeIntervalSince1970: TimeInterval(seconds))
        let span = TimeInterval(Self.occurrenceSearchDays * 86_400)
        let predicate = events.predicateForEvents(
            withStart: around.addingTimeInterval(-span), end: around.addingTimeInterval(span), calendars: nil)
        return events.events(matching: predicate).first { Self.id($0) == id }
    }

    public func event(id: String) -> StoreEvent? {
        locked { find(id).map(Self.store) }
    }

    /// Call inside `locked`. `writable`: only a calendar or list that allows changes (else any; the caller
    /// checks `allowsContentModifications` itself to answer `.readOnly`).
    private func calendar(named name: String?, for type: EKEntityType, writable: Bool = true) -> EKCalendar? {
        guard let name else {
            return type == .event
                ? events.defaultCalendarForNewEvents : events.defaultCalendarForNewReminders()
        }
        let folded = name.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil)
        return events.calendars(for: type).first {
            (!writable || $0.allowsContentModifications)
                && $0.title.folding(options: [.caseInsensitive, .diacriticInsensitive], locale: nil) == folded
        }
    }

    public func create(_ new: NewEvent) -> Result<StoreEvent, StoreFailure> {
        locked {
            guard let target = calendar(named: new.calendar, for: .event) else { return .failure(.notFound) }
            guard target.allowsContentModifications else { return .failure(.readOnly) }
            let event = EKEvent(eventStore: events)
            event.title = new.title
            event.startDate = new.start
            event.endDate = new.end
            event.location = new.location
            event.notes = new.notes
            event.calendar = target
            guard (try? events.save(event, span: .thisEvent, commit: true)) != nil else {
                return .failure(.failed)
            }
            return .success(Self.store(event))
        }
    }

    public func move(
        id: String, start: Date, end: Date, still: (StoreEvent) -> Bool
    ) -> Result<StoreEvent, StoreFailure> {
        locked {  // the re-read, the judged-facts check and the save are one critical section
            guard let event = find(id) else { return .failure(.notFound) }
            guard event.calendar?.allowsContentModifications == true else { return .failure(.readOnly) }
            guard still(Self.store(event)) else { return .failure(.stale) }
            event.startDate = start
            event.endDate = end
            guard (try? events.save(event, span: .thisEvent, commit: true)) != nil else {
                return .failure(.failed)
            }
            return .success(Self.store(event))
        }
    }

    public func delete(id: String, still: (StoreEvent) -> Bool) -> Result<StoreEvent, StoreFailure> {
        locked {  // the re-read, the judged-facts check and the removal are one critical section
            guard let event = find(id) else { return .failure(.notFound) }
            guard event.calendar?.allowsContentModifications == true else { return .failure(.readOnly) }
            let before = Self.store(event)
            guard still(before) else { return .failure(.stale) }
            guard (try? events.remove(event, span: .thisEvent, commit: true)) != nil else {
                return .failure(.failed)
            }
            return .success(before)
        }
    }

    public func reminders(list: String?) async -> [StoreReminder] {
        let calendars: [EKCalendar]? = locked {  // security pass: the store is only read under the lock
            list.map { name in calendar(named: name, for: .reminder, writable: false).map { [$0] } ?? [] }
        }
        if calendars?.isEmpty == true { return [] }
        let predicate = events.predicateForIncompleteReminders(
            withDueDateStarting: nil, ending: nil, calendars: calendars)
        let found: [StoreReminder] = await withCheckedContinuation { done in
            _ = events.fetchReminders(matching: predicate) { items in
                done.resume(
                    returning: (items ?? []).map(Self.reminder))
            }
        }
        return found
    }

    public func createReminder(title: String, due: Date?, list: String?) -> Result<String, StoreFailure> {
        locked {
            guard let target = calendar(named: list, for: .reminder, writable: false) else {
                return .failure(.notFound)
            }
            guard target.allowsContentModifications else { return .failure(.readOnly) }
            let item = EKReminder(eventStore: events)
            item.title = title
            item.calendar = target
            if let due {
                item.dueDateComponents = Calendar.current.dateComponents(
                    [.year, .month, .day, .hour, .minute], from: due)
            }
            guard (try? events.save(item, commit: true)) != nil else { return .failure(.failed) }
            return .success(item.calendarItemIdentifier)
        }
    }

    public func reminder(id: String) -> StoreReminder? {
        locked {
            guard let item = events.calendarItem(withIdentifier: id) as? EKReminder, !item.isCompleted else {
                return nil
            }
            return Self.reminder(item)
        }
    }

    public func complete(reminder id: String, still: (StoreReminder) -> Bool) -> Result<Void, StoreFailure> {
        locked {  // the re-read, the judged-facts check and the save are one critical section
            guard let item = events.calendarItem(withIdentifier: id) as? EKReminder, !item.isCompleted else {
                return .failure(.notFound)
            }
            guard item.calendar?.allowsContentModifications == true else { return .failure(.readOnly) }
            guard still(Self.reminder(item)) else { return .failure(.stale) }
            item.isCompleted = true
            guard (try? events.save(item, commit: true)) != nil else { return .failure(.failed) }
            return .success(())
        }
    }

    /// ADR 0088: given names only, read only while Contacts is already granted (never prompts), distinct.
    public func firstNames(limit: Int) -> [String] {
        guard limit > 0, access(.contacts) == .granted else { return [] }
        let request = CNContactFetchRequest(keysToFetch: [CNContactGivenNameKey as CNKeyDescriptor])
        var names: [String] = []
        var seen = Set<String>()
        try? people.enumerateContacts(with: request) { person, stop in
            let name = person.givenName.trimmingCharacters(in: .whitespacesAndNewlines)
            if !name.isEmpty, name.count <= 40, seen.insert(name.lowercased()).inserted { names.append(name) }
            if names.count >= limit { stop.pointee = true }
        }
        return names
    }

    public func contacts(matching name: String) -> [StoreContact] {
        let keys: [CNKeyDescriptor] = [
            CNContactFormatter.descriptorForRequiredKeys(for: .fullName),
            CNContactEmailAddressesKey as CNKeyDescriptor, CNContactPhoneNumbersKey as CNKeyDescriptor,
        ]
        let predicate = CNContact.predicateForContacts(matchingName: name)
        let found = (try? people.unifiedContacts(matching: predicate, keysToFetch: keys)) ?? []
        return found.prefix(IntegrationTools.contactsMax).map { person in
            StoreContact(
                name: CNContactFormatter.string(from: person, style: .fullName) ?? "",
                emails: person.emailAddresses.map { $0.value as String },
                phones: person.phoneNumbers.map { $0.value.stringValue })
        }
    }
}
