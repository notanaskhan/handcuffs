import Foundation
import HCAccess

/// In-memory accessibility tree for tests. Synthetic data only, never real user content. Lives in the
/// HCAccessTestSupport target, which only test targets depend on (F024).
/// Nodes live in a flat table so tests can build chains, wide trees and cycles; every
/// `attribute` / `attributeValues` / `isSettable` call is logged in `requests` so tests can assert what was
/// (never) requested, and every backend call (set-timeout included) is logged in order in `calls`.
/// `onCall` runs before each call so a test can advance a fake clock (F023).
public final class FakeAXBackend: AXBackend {
    /// A failure injected on one attribute of one node.
    public enum Fault: String, Decodable, Sendable {
        /// The call throws a plain failure (kAXErrorFailure, -25200).
        case `throw`
        /// The call returns `.missing` (unsupported / no value).
        case missing
        /// The call throws kAXErrorCannotComplete (-25204): the app is hung (or dead).
        case timeout
    }

    /// The index the app element has in `calls` (it is not an element of the tree).
    public static let appIndex = -1

    /// One backend call, in order.
    public enum Call: Equatable, Sendable {
        case setTimeout(Int, Double)
        case windowCount
        case rootWindows(max: Int)
        case read(Int, AXAttr)
        case count(Int, AXAttr)
        case values(Int, AXAttr, max: Int)
        case settable(Int, AXAttr)
        /// F057: `actionNames`, `linked`, `press` (AXPressBackend).
        case actions(Int)
        case link(Int, AXLink)
        case press(Int)
        case identifier(Int)
        /// `kAXFocusedUIElementAttribute` of the app element (fix-focus-flag).
        case focusedElement

        /// The node the call touches (the app element for `windowCount` / `rootWindows`).
        public var index: Int {
            switch self {
            case .setTimeout(let index, _), .read(let index, _), .count(let index, _),
                .values(let index, _, _),
                .settable(let index, _), .actions(let index), .link(let index, _), .press(let index),
                .identifier(let index):
                index
            case .windowCount, .rootWindows, .focusedElement: FakeAXBackend.appIndex
            }
        }

        public var isSetTimeout: Bool {
            if case .setTimeout = self { true } else { false }
        }
    }

    /// One bounded scalar read: which node, which attribute, and the bound the caller asked for.
    public struct BoundedRead: Equatable, Sendable {
        public let index: Int
        public let attr: AXAttr
        public let maxScalars: Int
    }

    public struct Element: Sendable {
        public var id: String?
        public var role: String?
        public var subrole: String?
        public var title: String?
        public var description: String?
        public var help: String?
        public var value: AXAttrValue = .missing
        public var frame: AXRect?
        public var enabled: Bool?
        public var focused: Bool?
        public var selected: Bool?
        /// pointer-click: `kAXSelectedAttribute` is settable on the element.
        public var selectable = false
        public var expanded: Bool?
        // `focused` is the element's own `AXFocused`, which an app may report on many elements at once (live
        // batch B: every visible FixtureApp outline cell). The walk's flag follows `appFocused` instead.
        public var valueSettable = false
        /// Throws from `isSettable` when set to `.throw` (or `.timeout`).
        public var settableFault: Fault?
        public var faults: [AXAttr: Fault] = [:]
        /// Raw values returned as-is (e.g. a non-string role); checked after faults, before the typed fields.
        public var raw: [AXAttr: AXAttrValue] = [:]
        public var children: [Int] = []
        /// `AXVisibleRows`; nil reads as `.missing` (unsupported).
        public var visibleRows: [Int]?
        /// `AXVisibleChildren`; nil reads as `.missing` (unsupported).
        public var visibleChildren: [Int]?
        /// `AXHeader`; nil reads as `.missing`.
        public var header: Int?
        /// F057: `AXUIElementCopyActionNames`; nil reads as unsupported.
        public var actions: [String]?
        /// F057 LOW-3: `kAXIdentifierAttribute`; nil reads as unsupported.
        public var axIdentifier: String?
        /// F186 Rev 3: a window's `kAXDefaultButtonAttribute`; nil reads as `.missing` (no default button).
        public var defaultButton: Int?
        /// return-smart: `AXAutocompleteValue`, `AXHasPopup`, `AXPopupValue`; nil reads as `.missing`.
        public var autocomplete: String?
        public var hasPopup: Bool?
        public var popupValue: String?

        public init(
            id: String? = nil, role: String? = nil, subrole: String? = nil, title: String? = nil,
            description: String? = nil, help: String? = nil, value: AXAttrValue = .missing,
            frame: AXRect? = nil
        ) {
            self.id = id
            self.role = role
            self.subrole = subrole
            self.title = title
            self.description = description
            self.help = help
            self.value = value
            self.frame = frame
        }
    }

    public struct Request: Equatable, Sendable {
        public let index: Int
        public let attr: AXAttr
    }

    /// Like an `AXUIElement` reference: handles for the same element are equal (CFEqual), but each one
    /// the fake hands out is a distinct reference with its own messaging timeout (F023 security review).
    struct Handle: AXNodeHandle {
        let index: Int
        let instance: Int

        static func == (lhs: Handle, rhs: Handle) -> Bool { lhs.index == rhs.index }
        func hash(into hasher: inout Hasher) { hasher.combine(index) }
    }

    public internal(set) var elements: [Element] = []
    public private(set) var requests: [Request] = []
    public private(set) var calls: [Call] = []
    /// Indices read through a reference whose own timeout was never set (must stay empty).
    public private(set) var untimedReads: [Int] = []
    private var nextInstance = 0
    /// The messaging timeout set on each element reference (by instance).
    var instanceTimeouts: [Int: Double] = [:]
    /// F057: the timeout in force on the reference each call in `calls` used (nil: none set, or a set-timeout).
    public private(set) var callTimeouts: [Double?] = []
    public private(set) var boundedReads: [BoundedRead] = []
    public var windows: [Int] = []
    /// F057: elements that no longer exist (every call on them throws kAXErrorInvalidUIElement).
    public var invalid: Set<Int> = []
    /// F057 press seam (`FakeAXPress.swift`): the app's pid, per-element owner overrides, what `press`
    /// returns, the effect it has (runs inside the call), the presses made, and the app's focused window (its
    /// focused element is `appFocused`, the walk's one source of truth).
    public var pid: Int32 = 4242
    public var owners: [Int: Int32] = [:]
    public var pressCode: PressCode = .success
    public var onPress: ((FakeAXBackend, Int) -> Void)?
    public internal(set) var presses: [Int] = []
    /// pointer-click: every AX action performed, with its element, and the code an action returns instead of
    /// `pressCode` (e.g. `.press: .actionUnsupported` while `.showMenu` works).
    public internal(set) var performed: [(Int, AXActName)] = []
    public var codes: [AXActName: PressCode] = [:]
    /// pointer-click: every `kAXSelected = true` write, and whether a write selects the element.
    public internal(set) var selects: [Int] = []
    public var selectWorks = true
    public var focusedWindow: Int?
    /// Faults on the app's focused-window read.
    public var focusFault: Fault?
    /// Faults on `linked` calls from a node (parent, window), by node index.
    public var linkFaults: [Int: Fault] = [:]
    public var windowsFault: Fault?
    /// The app element's `AXFocusedUIElement`: an element index (it need not be in the tree), or nil for
    /// none. The walk flags `focused` on this element only (fix-focus-flag).
    public var appFocused: Int?
    /// A failure injected on the app's focused-element read.
    public var appFocusedFault: Fault?
    /// Faults on `setTimeout`, by node index (`appIndex` for the app element).
    public var setTimeoutFaults: [Int: Fault] = [:]
    /// When false, string reads ignore `maxScalars` and return the whole string (to test the walker's own
    /// cap). When true (default) they are cut the way the real backend cuts them.
    public var honorsTextBound = true
    /// Runs before every backend call; tests advance a fake clock here.
    public var onCall: ((Call) -> Void)?

    public init() {}

    /// Adds an element; with no parent it becomes a root window. Returns its index.
    @discardableResult
    public func add(_ element: Element, under parent: Int? = nil) -> Int {
        elements.append(element)
        let index = elements.count - 1
        if let parent {
            elements[parent].children.append(index)
        } else {
            windows.append(index)
        }
        return index
    }

    /// Adds an existing element as a further child (for cycles and shared nodes).
    public func link(_ child: Int, under parent: Int) {
        elements[parent].children.append(child)
    }

    public func inject(_ fault: Fault, _ attr: AXAttr, at index: Int) {
        elements[index].faults[attr] = fault
    }

    public func update(_ index: Int, _ change: (inout Element) -> Void) {
        change(&elements[index])
    }

    public func index(of id: String) -> Int? {
        elements.firstIndex { $0.id == id }
    }

    /// A fresh reference to element `index` (equal to every other reference to it).
    public func node(_ index: Int) -> AXNode {
        nextInstance += 1
        return AXNode(Handle(index: index, instance: nextInstance))
    }

    public func requested(_ attr: AXAttr, at index: Int) -> Bool {
        requests.contains(Request(index: index, attr: attr))
    }

    /// Every index that had any read (anything but a set-timeout call).
    public var readIndices: Set<Int> {
        Set(calls.filter { !$0.isSetTimeout }.map(\.index))
    }

    // MARK: AXBackend

    public func application(pid: pid_t) -> AXNode {
        node(Self.appIndex)
    }

    public func setTimeout(_ node: AXNode, seconds: Double) throws {
        guard let handle = node.handle(as: Handle.self) else { throw AXBackendError(code: -25202) }
        record(.setTimeout(handle.index, seconds))
        try raise(setTimeoutFaults[handle.index])
        instanceTimeouts[handle.instance] = seconds
    }

    public func rootWindowCount(of app: AXNode) throws -> Int? {
        record(.windowCount)
        checkTimed(app)
        try requireApp(app)
        if windowsFault == .missing { return nil }
        try raise(windowsFault)
        return windows.count
    }

    public func rootWindows(of app: AXNode, max: Int) throws -> [AXNode]? {
        record(.rootWindows(max: max))
        checkTimed(app)
        try requireApp(app)
        if windowsFault == .missing { return nil }
        try raise(windowsFault)
        return windows.prefix(Swift.max(0, max)).map(node)
    }

    public func focusedElement(of app: AXNode) throws -> AXNode? {
        record(.focusedElement)
        checkTimed(app)
        try requireApp(app)
        if appFocusedFault == .missing { return nil }
        try raise(appFocusedFault)
        return appFocused.map(node)
    }

    public func attribute(_ node: AXNode, _ name: AXAttr, maxScalars: Int) throws -> AXAttrValue {
        let index = try resolve(node)
        record(.read(index, name))
        checkTimed(node)
        requests.append(Request(index: index, attr: name))
        boundedReads.append(BoundedRead(index: index, attr: name, maxScalars: maxScalars))
        let element = elements[index]
        if element.faults[name] == .missing { return .missing }
        try raise(element.faults[name])
        let value = element.raw[name] ?? Self.read(element, name, node: self.node)
        guard honorsTextBound, case .string(let text) = value else { return value }
        return .string(Self.bounded(text, maxScalars: maxScalars))
    }

    public func attributeCount(_ node: AXNode, _ name: AXAttr) throws -> Int? {
        let index = try resolve(node)
        record(.count(index, name))
        checkTimed(node)
        return try list(index, name)?.count
    }

    public func attributeValues(_ node: AXNode, _ name: AXAttr, max: Int) throws -> [AXNode]? {
        let index = try resolve(node)
        record(.values(index, name, max: max))
        checkTimed(node)
        return try list(index, name)?.prefix(Swift.max(0, max)).map(self.node)
    }

    /// An element-array attribute (logged in `requests`), after faults; nil when unsupported.
    private func list(_ index: Int, _ name: AXAttr) throws -> [Int]? {
        requests.append(Request(index: index, attr: name))
        let element = elements[index]
        if element.faults[name] == .missing { return nil }
        try raise(element.faults[name])
        return switch name {
        case .children: element.children
        case .visibleRows: element.visibleRows
        case .visibleChildren: element.visibleChildren
        default: nil
        }
    }

    func checkTimed(_ node: AXNode) {
        guard let handle = node.handle(as: Handle.self) else { return }
        if !callTimeouts.isEmpty { callTimeouts[callTimeouts.count - 1] = instanceTimeouts[handle.instance] }
        guard instanceTimeouts[handle.instance] == nil else { return }
        untimedReads.append(handle.index)
    }

    private func requireApp(_ app: AXNode) throws {
        guard app.handle(as: Handle.self)?.index == Self.appIndex else { throw AXBackendError(code: -25202) }
    }

    public func isSettable(_ node: AXNode, _ name: AXAttr) throws -> Bool {
        let index = try resolve(node)
        record(.settable(index, name))
        checkTimed(node)
        requests.append(Request(index: index, attr: name))
        try raise(elements[index].settableFault)
        if name == .selected { return elements[index].selectable }
        return name == .value && elements[index].valueSettable
    }

    func record(_ call: Call) {
        onCall?(call)
        calls.append(call)
        callTimeouts.append(nil)
    }

    func raise(_ fault: Fault?) throws {
        switch fault {
        case .throw?: throw AXBackendError(code: -25200)
        case .timeout?: throw AXBackendError(code: AXBackendError.cannotComplete)
        case .missing?, nil: return
        }
    }

    /// The same cut as the real backend: at most `2 * maxScalars` UTF-16 units, never splitting a pair.
    static func bounded(_ text: String, maxScalars: Int) -> String {
        let limit = 2 * maxScalars
        var units = 0
        var view = String.UnicodeScalarView()
        for scalar in text.unicodeScalars {
            units += scalar.utf16.count
            guard units <= limit else { break }
            view.append(scalar)
        }
        return String(view)
    }

    func resolve(_ node: AXNode) throws -> Int {
        guard let handle = node.handle(as: Handle.self), elements.indices.contains(handle.index),
            !invalid.contains(handle.index)
        else {
            throw AXBackendError(code: -25202)
        }
        return handle.index
    }

    private static func read(_ element: Element, _ name: AXAttr, node: (Int) -> AXNode) -> AXAttrValue {
        func text(_ value: String?) -> AXAttrValue { value.map(AXAttrValue.string) ?? .missing }
        func flag(_ value: Bool?) -> AXAttrValue { value.map(AXAttrValue.bool) ?? .missing }
        switch name {
        case .role: return text(element.role)
        case .subrole: return text(element.subrole)
        case .title: return text(element.title)
        case .description: return text(element.description)
        case .help: return text(element.help)
        case .value: return element.value
        case .position: return element.frame.map { .point($0.x, $0.y) } ?? .missing
        case .size: return element.frame.map { .size($0.width, $0.height) } ?? .missing
        case .enabled: return flag(element.enabled)
        case .focused: return flag(element.focused)
        case .selected: return flag(element.selected)
        case .expanded: return flag(element.expanded)
        case .children: return .nodes(element.children.map(node))
        case .visibleRows: return element.visibleRows.map { .nodes($0.map(node)) } ?? .missing
        case .visibleChildren: return element.visibleChildren.map { .nodes($0.map(node)) } ?? .missing
        case .header: return element.header.map { .nodes([node($0)]) } ?? .missing
        case .defaultButton: return element.defaultButton.map { .nodes([node($0)]) } ?? .missing
        case .autocompleteValue: return text(element.autocomplete)
        case .hasPopup: return flag(element.hasPopup)
        case .popupValue: return text(element.popupValue)
        case .url: return .missing  // v0.2: fakes have no web pages
        }
    }
}
