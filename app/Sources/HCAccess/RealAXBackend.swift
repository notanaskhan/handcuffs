import ApplicationServices
import Foundation

// The only HCAccess file that talks to the AX API. Compiled and type-checked; never called by tests
// (it needs the Accessibility permission). Read-only: it never sets an attribute or performs an action.
// Docs (checked 2026-12-16, macOS 15.5 SDK headers HIServices/AXUIElement.h, AXValue.h, AXError.h):
// https://developer.apple.com/documentation/applicationservices/1459374-axuielementcreateapplication
// https://developer.apple.com/documentation/applicationservices/1462085-axuielementcopyattributevalue
// https://developer.apple.com/documentation/applicationservices/1459972-axuielementisattributesettable
// https://developer.apple.com/documentation/applicationservices/1462933-axvaluegetvalue
// https://developer.apple.com/documentation/corefoundation/cfequal(_:_:)
// https://developer.apple.com/documentation/corefoundation/cfhash(_:)
// F023 (checked 2026-12-17 against the same 15.5 SDK headers and the pages below):
// - AXUIElementSetMessagingTimeout: "Setting the timeout on another accessibility object sets it only for
//   that object, not for other accessibility objects that are equal to it", so it is set on every element
//   reference we read (never on the system-wide element, which would change it for the whole process).
//   https://developer.apple.com/documentation/applicationservices/1459345-axuielementsetmessagingtimeout
// - AXUIElementGetAttributeValueCount + AXUIElementCopyAttributeValues ("useful for dealing with large
//   arrays, for example, a table view with a large number of children"): at most `max` elements are
//   copied, and the count tells the walker whether the list was cut.
//   https://developer.apple.com/documentation/applicationservices/1459066-axuielementgetattributevaluecoun
//   https://developer.apple.com/documentation/applicationservices/1462060-axuielementcopyattributevalues
// - kAXErrorCannotComplete (-25204): messaging failed, usually the timeout; mapped to
//   `AXBackendError.isTimeout`. https://developer.apple.com/documentation/applicationservices/axerror/cannotcomplete
// - kAXVisibleRowsAttribute, kAXVisibleChildrenAttribute, kAXHeaderAttribute (AXAttributeConstants.h).
// - Strings: CFStringGetLength, then CFStringCreateWithSubstring of at most 2 × maxScalars UTF-16 units
//   (never splitting a surrogate pair) before bridging to Swift, so a 10 MB title is never bridged or
//   scanned. The IPC copy of the full value into our process is still paid; only the 0.15 s timeout bounds it.
//   https://developer.apple.com/documentation/corefoundation/cfstringgetlength(_:)
//   https://developer.apple.com/documentation/corefoundation/cfstringcreatewithsubstring(_:_:_:)

/// An `AXUIElement` compared with `CFEqual` and hashed with `CFHash`. AX elements are immutable
/// references, so sharing them across threads is safe.
struct AXElementHandle: AXNodeHandle, @unchecked Sendable {
    let element: AXUIElement

    static func == (lhs: AXElementHandle, rhs: AXElementHandle) -> Bool {
        CFEqual(lhs.element, rhs.element)
    }

    func hash(into hasher: inout Hasher) {
        hasher.combine(CFHash(element))
    }
}

public struct RealAXBackend: AXBackend, Sendable {
    public init() {}

    // Every method below except `application` makes exactly one IPC call (F023 evaluator fix): the walker
    // checks its budget before each, so the walk ends by budget + one call.

    /// Element lists returned through `attribute` (not used by the walker) are cut at this many.
    static let listCap = 200

    public func application(pid: pid_t) -> AXNode {
        AXNode(AXElementHandle(element: AXUIElementCreateApplication(pid)))
    }

    public func setTimeout(_ node: AXNode, seconds: Double) throws {
        let error = AXUIElementSetMessagingTimeout(try Self.element(node), Float(seconds))
        guard error == .success else { throw AXBackendError(code: error.rawValue) }
    }

    public func rootWindowCount(of app: AXNode) throws -> Int? {
        try count(Self.element(app), kAXWindowsAttribute)
    }

    public func rootWindows(of app: AXNode, max: Int) throws -> [AXNode]? {
        try values(Self.element(app), kAXWindowsAttribute, max: max)
    }

    /// fix-focus-flag: the one place HCAccess reads `kAXFocusedUIElementAttribute` (the walk and, through
    /// `RealAXEditBackend`, the act path's per-key focus check).
    /// https://developer.apple.com/documentation/applicationservices/kaxfocuseduielementattribute
    public func focusedElement(of app: AXNode) throws -> AXNode? {
        guard let raw = try copy(Self.element(app), kAXFocusedUIElementAttribute),
            CFGetTypeID(raw) == AXUIElementGetTypeID()
        else { return nil }
        return AXNode(AXElementHandle(element: unsafeDowncast(raw, to: AXUIElement.self)))
    }

    public func attribute(_ node: AXNode, _ name: AXAttr, maxScalars: Int) throws -> AXAttrValue {
        let element = try Self.element(node)
        switch name {
        case .children, .visibleRows, .visibleChildren:
            let list = try values(element, Self.attributeName(name), max: Self.listCap)
            return list.map { .nodes($0) } ?? .missing
        case .header, .defaultButton:
            guard let raw = try copy(element, Self.attributeName(name)) else { return .missing }
            return .nodes(Self.elements(raw, limit: 1))
        case .position:
            guard let raw = try copy(element, kAXPositionAttribute),
                let point: CGPoint = Self.unwrap(raw, .cgPoint, CGPoint.zero)
            else { return .missing }
            return .point(Double(point.x), Double(point.y))
        case .size:
            guard let raw = try copy(element, kAXSizeAttribute),
                let extent: CGSize = Self.unwrap(raw, .cgSize, CGSize.zero)
            else { return .missing }
            return .size(Double(extent.width), Double(extent.height))
        default:
            guard let raw = try copy(element, Self.attributeName(name)) else { return .missing }
            return Self.scalar(raw, maxScalars: maxScalars)
        }
    }

    public func attributeCount(_ node: AXNode, _ name: AXAttr) throws -> Int? {
        try count(Self.element(node), Self.attributeName(name))
    }

    public func attributeValues(_ node: AXNode, _ name: AXAttr, max: Int) throws -> [AXNode]? {
        try values(Self.element(node), Self.attributeName(name), max: max)
    }

    /// One AXUIElementGetAttributeValueCount call; nil for unsupported / no value.
    private func count(_ element: AXUIElement, _ attribute: String) throws -> Int? {
        var count: CFIndex = 0
        let error = AXUIElementGetAttributeValueCount(element, attribute as CFString, &count)
        switch error {
        case .success: return Swift.max(count, 0)
        case .attributeUnsupported, .noValue: return nil
        default: throw AXBackendError(code: error.rawValue)
        }
    }

    /// One AXUIElementCopyAttributeValues call for at most `max` elements from index 0; nil for
    /// unsupported / no value. (`maxValues` "may be more or less than the number of values".)
    private func values(_ element: AXUIElement, _ attribute: String, max: Int) throws -> [AXNode]? {
        guard max > 0 else { return [] }
        var raw: CFArray?
        let error = AXUIElementCopyAttributeValues(element, attribute as CFString, 0, max, &raw)
        switch error {
        case .success: break
        case .attributeUnsupported, .noValue: return nil
        default: throw AXBackendError(code: error.rawValue)
        }
        guard let raw else { return nil }
        return Self.elements(raw, limit: max)
    }

    public func isSettable(_ node: AXNode, _ name: AXAttr) throws -> Bool {
        let element = try Self.element(node)
        var settable = DarwinBoolean(false)
        let error = AXUIElementIsAttributeSettable(element, Self.attributeName(name) as CFString, &settable)
        switch error {
        case .success: return settable.boolValue
        case .attributeUnsupported, .noValue: return false
        default: throw AXBackendError(code: error.rawValue)
        }
    }

    /// Copies one attribute: nil for unsupported / no value, throws for any other failure.
    private func copy(_ element: AXUIElement, _ attribute: String) throws -> CFTypeRef? {
        var value: CFTypeRef?
        let error = AXUIElementCopyAttributeValue(element, attribute as CFString, &value)
        switch error {
        case .success: return value
        case .attributeUnsupported, .noValue: return nil
        default: throw AXBackendError(code: error.rawValue)
        }
    }

    private static func unwrap<T: BitwiseCopyable>(_ raw: CFTypeRef, _ type: AXValueType, _ initial: T) -> T?
    {
        guard CFGetTypeID(raw) == AXValueGetTypeID() else { return nil }
        let value = unsafeDowncast(raw, to: AXValue.self)
        guard AXValueGetType(value) == type else { return nil }
        var result = initial
        return AXValueGetValue(value, type, &result) ? result : nil
    }

    private static func scalar(_ raw: CFTypeRef, maxScalars: Int) -> AXAttrValue {
        let type = CFGetTypeID(raw)
        if type == CFStringGetTypeID() {
            return .string(bounded(unsafeDowncast(raw, to: CFString.self), maxScalars: maxScalars))
        }
        if type == CFBooleanGetTypeID() {
            return .bool(CFBooleanGetValue(unsafeDowncast(raw, to: CFBoolean.self)))
        }
        if type == CFURLGetTypeID() {  // v0.2: AXURL (kAXURLAttribute) is a CFURL
            guard let url = CFURLGetString(unsafeDowncast(raw, to: CFURL.self)) else { return .missing }
            return .string(bounded(url, maxScalars: maxScalars))
        }
        if type == CFNumberGetTypeID() {
            var number = 0.0
            let ok = CFNumberGetValue(unsafeDowncast(raw, to: CFNumber.self), .doubleType, &number)
            return ok ? .number(number) : .missing
        }
        return .missing
    }

    /// At most `2 * maxScalars` UTF-16 units (so at least `maxScalars` scalars) are bridged; a cut never
    /// splits a surrogate pair. The length check and the substring are O(1) / O(cut) on the CFString.
    private static func bounded(_ string: CFString, maxScalars: Int) -> String {
        let length = CFStringGetLength(string)
        var cut = CFIndex(2 * Swift.max(maxScalars, 0))
        guard length > cut else { return string as String }
        if cut > 0, CFStringIsSurrogateHighCharacter(CFStringGetCharacterAtIndex(string, cut - 1)) {
            cut -= 1
        }
        guard let head = CFStringCreateWithSubstring(nil, string, CFRange(location: 0, length: cut)) else {
            return ""
        }
        return head as String
    }

    /// The elements of an array value, or the element itself for a single-element value (`AXHeader`).
    /// Up to `limit` elements of an array value (or the element itself, for a single-element value such
    /// as `AXHeader`). The array is walked with CFArrayGetCount / CFArrayGetValueAtIndex up to `limit` and
    /// never bridged whole (F023 security review).
    /// https://developer.apple.com/documentation/corefoundation/cfarraygetvalueatindex(_:_:)
    private static func elements(_ raw: CFTypeRef, limit: Int) -> [AXNode] {
        guard limit > 0 else { return [] }
        if CFGetTypeID(raw) == AXUIElementGetTypeID() {
            return [AXNode(AXElementHandle(element: unsafeDowncast(raw, to: AXUIElement.self)))]
        }
        guard CFGetTypeID(raw) == CFArrayGetTypeID() else { return [] }
        let array = unsafeDowncast(raw, to: CFArray.self)
        let count = Swift.min(CFArrayGetCount(array), limit)
        var nodes: [AXNode] = []
        nodes.reserveCapacity(Swift.max(count, 0))
        for index in 0..<Swift.max(count, 0) {
            guard let pointer = CFArrayGetValueAtIndex(array, index) else { continue }
            let item = Unmanaged<AnyObject>.fromOpaque(pointer).takeUnretainedValue()
            guard CFGetTypeID(item) == AXUIElementGetTypeID() else { continue }
            nodes.append(AXNode(AXElementHandle(element: unsafeDowncast(item, to: AXUIElement.self))))
        }
        return nodes
    }

    private static func element(_ node: AXNode) throws -> AXUIElement {
        guard let handle = node.handle(as: AXElementHandle.self) else {
            throw AXBackendError(code: AXError.illegalArgument.rawValue)
        }
        return handle.element
    }

    private static func attributeName(_ attr: AXAttr) -> String {
        switch attr {
        case .role: kAXRoleAttribute
        case .subrole: kAXSubroleAttribute
        case .title: kAXTitleAttribute
        case .description: kAXDescriptionAttribute
        case .help: kAXHelpAttribute
        case .value: kAXValueAttribute
        case .position: kAXPositionAttribute
        case .size: kAXSizeAttribute
        case .enabled: kAXEnabledAttribute
        case .focused: kAXFocusedAttribute
        case .selected: kAXSelectedAttribute
        case .expanded: kAXExpandedAttribute
        case .children: kAXChildrenAttribute
        case .visibleRows: kAXVisibleRowsAttribute
        case .visibleChildren: kAXVisibleChildrenAttribute
        case .header: kAXHeaderAttribute
        case .defaultButton: kAXDefaultButtonAttribute
        // Chromium/WebKit attribute names (no SDK constant); probed read-only on Chrome 2026-12-23.
        case .autocompleteValue: "AXAutocompleteValue"
        case .hasPopup: "AXHasPopup"
        case .popupValue: "AXPopupValue"
        case .url: kAXURLAttribute
        }
    }
}
