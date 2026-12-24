import Foundation

/// integrations (protocol v1.22, ADR 0085): the `integration` member's args (inside `input.args.integration`)
/// and its answer (`input_result.integration`). One interface per capability; the client's provider (EventKit,
/// Contacts) sits behind it. Times are the Mac's local wall-clock minutes ("YYYY-MM-DDTHH:MM"). Titles,
/// locations, names, emails and phone numbers are the user's own data: never logged.
public enum IntegrationCapability: String, Codable, Sendable, CaseIterable {
    case calendar, reminders, contacts
}

public enum IntegrationOp: String, Codable, Sendable, CaseIterable {
    case stat, list, create, move, delete, complete, resolve
}

public enum IntegrationSpan: String, Codable, Sendable, CaseIterable {
    case today, tomorrow
    case thisWeek = "this_week"
    case overdue, all, range
}

/// The stat's facts the gate judged for an event move or delete; re-read right before the change.
/// For a to-do (complete): `start` is its due time, `end` nil, `collection` its list.
public struct IntegrationJudged: Codable, Sendable, Equatable {
    /// Others are notified: attendees, or an organizer who isn't the user.
    public var hasAttendees: Bool
    @Nullable public var start: String?
    @Nullable public var end: String?
    @Nullable public var collection: String?

    public init(hasAttendees: Bool, start: String?, end: String?, collection: String? = nil) {
        self.hasAttendees = hasAttendees
        self.start = start
        self.end = end
        self.collection = collection
    }
}

public struct IntegrationArgs: Codable, Sendable, Equatable {
    public var capability: IntegrationCapability
    public var op: IntegrationOp
    @Nullable public var purpose: IntegrationOp?
    @Nullable public var span: IntegrationSpan?
    @Nullable public var start: String?
    @Nullable public var end: String?
    @Nullable public var id: String?
    @Nullable public var title: String?
    @Nullable public var collection: String?
    @Nullable public var location: String?
    @Nullable public var notes: String?
    @Nullable public var due: String?
    @Nullable public var name: String?
    @Nullable public var judged: IntegrationJudged?

    public init(
        capability: IntegrationCapability, op: IntegrationOp, purpose: IntegrationOp? = nil,
        span: IntegrationSpan? = nil, start: String? = nil, end: String? = nil, id: String? = nil,
        title: String? = nil, collection: String? = nil, location: String? = nil, notes: String? = nil,
        due: String? = nil, name: String? = nil, judged: IntegrationJudged? = nil
    ) {
        self.capability = capability
        self.op = op
        self.purpose = purpose
        self.span = span
        self.start = start
        self.end = end
        self.id = id
        self.title = title
        self.collection = collection
        self.location = location
        self.notes = notes
        self.due = due
        self.name = name
        self.judged = judged
    }
}

public struct IntegrationEvent: Codable, Sendable, Equatable {
    public var id: String
    public var title: String
    public var start: String
    public var end: String
    public var allDay: Bool
    @Nullable public var location: String?
    @Nullable public var calendar: String?
    public var hasAttendees: Bool
    @Nullable public var joinLink: String?
    /// One occurrence of a repeating event: a change touches this occurrence only.
    public var repeats: Bool

    public init(
        id: String, title: String, start: String, end: String, allDay: Bool, location: String?,
        calendar: String?, hasAttendees: Bool, joinLink: String?, repeats: Bool = false
    ) {
        self.repeats = repeats
        self.id = id
        self.title = title
        self.start = start
        self.end = end
        self.allDay = allDay
        self.location = location
        self.calendar = calendar
        self.hasAttendees = hasAttendees
        self.joinLink = joinLink
    }
}

public struct IntegrationReminder: Codable, Sendable, Equatable {
    public var id: String
    public var title: String
    @Nullable public var due: String?
    @Nullable public var list: String?
    public var done: Bool

    public init(id: String, title: String, due: String?, list: String?, done: Bool) {
        self.id = id
        self.title = title
        self.due = due
        self.list = list
        self.done = done
    }
}

public struct IntegrationContact: Codable, Sendable, Equatable {
    public var name: String
    public var emails: [String]
    public var phones: [String]

    public init(name: String, emails: [String], phones: [String]) {
        self.name = name
        self.emails = emails
        self.phones = phones
    }
}

public enum IntegrationUndoOp: String, Codable, Sendable {
    case created, moved, deleted, completed
}

/// One undo record: created (id), moved (id and the times before), deleted (the event as it was), completed.
public struct IntegrationUndo: Codable, Sendable, Equatable {
    public var op: IntegrationUndoOp
    public var id: String
    @Nullable public var start: String?
    @Nullable public var end: String?
    @Nullable public var event: IntegrationEvent?

    public init(
        op: IntegrationUndoOp, id: String, start: String? = nil, end: String? = nil,
        event: IntegrationEvent? = nil
    ) {
        self.op = op
        self.id = id
        self.start = start
        self.end = end
        self.event = event
    }
}

public struct IntegrationOutcome: Codable, Sendable, Equatable {
    @Nullable public var events: [IntegrationEvent]?
    @Nullable public var reminders: [IntegrationReminder]?
    @Nullable public var contacts: [IntegrationContact]?
    @Nullable public var more: Int?
    @Nullable public var item: IntegrationEvent?
    @Nullable public var undo: IntegrationUndo?

    public init(
        events: [IntegrationEvent]? = nil, reminders: [IntegrationReminder]? = nil,
        contacts: [IntegrationContact]? = nil, more: Int? = nil, item: IntegrationEvent? = nil,
        undo: IntegrationUndo? = nil
    ) {
        self.events = events
        self.reminders = reminders
        self.contacts = contacts
        self.more = more
        self.item = item
        self.undo = undo
    }
}
