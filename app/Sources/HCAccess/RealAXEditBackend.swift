import ApplicationServices
import Foundation

// F049 (contract § 2.5, ADR 0033): the act path's AX calls. Compiled and type-checked; never called by tests
// (it needs the Accessibility permission). Its two writes are `kAXSelectedTextAttribute` and (F058, ADR 0041)
// `kAXSelectedTextRangeAttribute` (guardrails: no other attribute is set here, never the value, nothing is
// performed, never the system-wide element). Docs (checked at build, see ADRs 0033 and 0041 for the versions;
// AXValueCreate: https://developer.apple.com/documentation/applicationservices/1459351-axvaluecreate):
// https://developer.apple.com/documentation/applicationservices/axuielement_h
// - The app's focused UI element through RealAXBackend.focusedElement (one reader, fix-focus-flag);
// - AXUIElementCopyAttributeValue with kAXSelectedTextRangeAttribute (an
//   AXValue of type CFRange), kAXValueAttribute and (chrome-typing, an empty field with no value)
//   kAXNumberOfCharactersAttribute; AXUIElementIsAttributeSettable; AXUIElementGetPid;
//   AXUIElementSetAttributeValue with kAXSelectedTextAttribute (AXAttributeConstants.h).
// F060 focus-first (keystroke-typing, checked 2026-12-22): kAXFocusedAttribute set to kCFBooleanTrue, macOS 10.2+:
// "you can set the value of the AXFocused attribute to true to accept keyboard focus"
// (https://developer.apple.com/documentation/applicationservices/kaxfocusedattribute). Never false.

public struct RealAXEditBackend: AXEditBackend, Sendable {
    public init() {}

    /// The same read as the walk's focused flag (fix-focus-flag), so the focus the gate judged and the focus
    /// checked per key come from one source: the app's focused UI element.
    public func focusedElement(of app: AXNode) throws -> AXNode? {
        try RealAXBackend().focusedElement(of: app)
    }

    public func ownerPID(of node: AXNode) throws -> Int32? {
        var pid: pid_t = 0
        let error = AXUIElementGetPid(try Self.element(node), &pid)
        guard error == .success else { throw AXBackendError(code: error.rawValue) }
        return pid > 0 ? pid : nil
    }

    public func selectedRange(of node: AXNode) throws -> (location: Int, length: Int)? {
        guard let raw = try copy(Self.element(node), kAXSelectedTextRangeAttribute),
            CFGetTypeID(raw) == AXValueGetTypeID()
        else { return nil }
        let value = unsafeDowncast(raw, to: AXValue.self)
        var range = CFRange(location: 0, length: 0)
        guard AXValueGetType(value) == .cfRange, AXValueGetValue(value, .cfRange, &range),
            range.location >= 0, range.length >= 0
        else { return nil }
        return (range.location, range.length)
    }

    public func canSetSelectedText(_ node: AXNode) throws -> Bool {
        try Self.settable(node, kAXSelectedTextAttribute)
    }

    public func canSetSelectedRange(_ node: AXNode) throws -> Bool {
        try Self.settable(node, kAXSelectedTextRangeAttribute)
    }

    /// F058 (ADR 0041): `AXValueCreate(.cfRange, &range)`, then the one range write.
    public func setSelectedRange(_ node: AXNode, location: Int, length: Int) throws {
        guard location >= 0, length >= 0 else { throw AXBackendError(code: AXError.illegalArgument.rawValue) }
        var range = CFRange(location: location, length: length)
        guard let value = AXValueCreate(.cfRange, &range) else {
            throw AXBackendError(code: AXError.illegalArgument.rawValue)
        }
        let error = AXUIElementSetAttributeValue(
            try Self.element(node), kAXSelectedTextRangeAttribute as CFString, value)
        guard error == .success else { throw AXBackendError(code: error.rawValue) }
    }

    /// F060: the one focus write, to true only.
    public func setFocused(_ node: AXNode) throws {
        let error = AXUIElementSetAttributeValue(
            try Self.element(node), kAXFocusedAttribute as CFString, kCFBooleanTrue)
        guard error == .success else { throw AXBackendError(code: error.rawValue) }
    }

    private static func settable(_ node: AXNode, _ attribute: String) throws -> Bool {
        var settable = DarwinBoolean(false)
        let error = AXUIElementIsAttributeSettable(try element(node), attribute as CFString, &settable)
        switch error {
        case .success: return settable.boolValue
        case .attributeUnsupported, .noValue: return false
        default: throw AXBackendError(code: error.rawValue)
        }
    }

    public func setSelectedText(_ node: AXNode, _ text: String) throws {
        let error = AXUIElementSetAttributeValue(
            try Self.element(node), kAXSelectedTextAttribute as CFString, text as CFString)
        guard error == .success else { throw AXBackendError(code: error.rawValue) }
    }

    /// chrome-typing: an empty text area can report no value at all. Live (Notes, macOS 27.2.1, read-only): a
    /// new note's body answers `kAXValueAttribute` with `kAXErrorNoValue` and `kAXNumberOfCharactersAttribute`
    /// with 0, so every insert into a new note failed `unsupported`. Exactly that pair reads as the empty
    /// string; anything else without a string value is still unreadable (nil).
    public func stringValue(of node: AXNode, maxUTF16: Int) throws -> String? {
        let element = try Self.element(node)
        let (error, value) = read(element, kAXValueAttribute)
        switch error {
        case .success: break
        case .noValue: return try emptyCount(element) ? "" : nil
        case .attributeUnsupported: return nil
        default: throw AXBackendError(code: error.rawValue)
        }
        guard let raw = value, CFGetTypeID(raw) == CFStringGetTypeID() else { return nil }
        let string = unsafeDowncast(raw, to: CFString.self)
        let length = CFStringGetLength(string)
        guard length > maxUTF16 else { return string as String }
        return nil  // longer than the read-back bound: unverifiable, never bridged whole
    }

    /// `kAXNumberOfCharactersAttribute` is exactly the number 0.
    private func emptyCount(_ element: AXUIElement) throws -> Bool {
        guard let raw = try copy(element, kAXNumberOfCharactersAttribute),
            CFGetTypeID(raw) == CFNumberGetTypeID()
        else { return false }
        var count: Int64 = -1
        guard CFNumberGetValue(unsafeDowncast(raw, to: CFNumber.self), .sInt64Type, &count) else {
            return false
        }
        return count == 0
    }

    private func read(_ element: AXUIElement, _ attribute: String) -> (AXError, CFTypeRef?) {
        var value: CFTypeRef?
        let error = AXUIElementCopyAttributeValue(element, attribute as CFString, &value)
        return (error, value)
    }

    private func copy(_ element: AXUIElement, _ attribute: String) throws -> CFTypeRef? {
        let (error, value) = read(element, attribute)
        switch error {
        case .success: return value
        case .attributeUnsupported, .noValue: return nil
        default: throw AXBackendError(code: error.rawValue)
        }
    }

    private static func element(_ node: AXNode) throws -> AXUIElement {
        guard let handle = node.handle(as: AXElementHandle.self) else {
            throw AXBackendError(code: AXError.illegalArgument.rawValue)
        }
        return handle.element
    }
}
