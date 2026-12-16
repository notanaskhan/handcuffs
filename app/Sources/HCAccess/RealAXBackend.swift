import ApplicationServices
import Foundation

// The only HCAccess file that talks to the AX API. Compiled and type-checked; never called by tests
// (it needs the Accessibility permission). Per-call timeouts and visible rows arrive with F023.
// Docs (checked 2026-12-16, macOS 15.5 SDK headers HIServices/AXUIElement.h, AXValue.h, AXError.h):
// https://developer.apple.com/documentation/applicationservices/1459374-axuielementcreateapplication
// https://developer.apple.com/documentation/applicationservices/1462085-axuielementcopyattributevalue
// https://developer.apple.com/documentation/applicationservices/1459972-axuielementisattributesettable
// https://developer.apple.com/documentation/applicationservices/1462933-axvaluegetvalue
// https://developer.apple.com/documentation/corefoundation/cfequal(_:_:)
// https://developer.apple.com/documentation/corefoundation/cfhash(_:)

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

public struct RealAXBackend: AXBackend {
    public init() {}

    public func rootWindows(pid: pid_t) throws -> [AXNode] {
        let app = AXUIElementCreateApplication(pid)
        guard let windows = try copy(app, kAXWindowsAttribute) else { return [] }
        return Self.elements(windows)
    }

    public func attribute(_ node: AXNode, _ name: AXAttr) throws -> AXAttrValue {
        let element = try Self.element(node)
        switch name {
        case .frame: return try frame(element)
        case .children, .visibleRows:
            guard let raw = try copy(element, Self.attributeName(name)) else { return .missing }
            return .nodes(Self.elements(raw))
        default:
            guard let raw = try copy(element, Self.attributeName(name)) else { return .missing }
            return Self.scalar(raw)
        }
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

    /// AX has no single public frame attribute; position + size together make the frame.
    private func frame(_ element: AXUIElement) throws -> AXAttrValue {
        guard let position = try copy(element, kAXPositionAttribute),
            let size = try copy(element, kAXSizeAttribute),
            let point: CGPoint = Self.unwrap(position, .cgPoint, CGPoint.zero),
            let extent: CGSize = Self.unwrap(size, .cgSize, CGSize.zero)
        else { return .missing }
        return .rect(
            AXRect(
                x: Double(point.x), y: Double(point.y), width: Double(extent.width),
                height: Double(extent.height)))
    }

    private static func unwrap<T: BitwiseCopyable>(_ raw: CFTypeRef, _ type: AXValueType, _ initial: T) -> T?
    {
        guard CFGetTypeID(raw) == AXValueGetTypeID() else { return nil }
        let value = unsafeDowncast(raw, to: AXValue.self)
        guard AXValueGetType(value) == type else { return nil }
        var result = initial
        return AXValueGetValue(value, type, &result) ? result : nil
    }

    private static func scalar(_ raw: CFTypeRef) -> AXAttrValue {
        let type = CFGetTypeID(raw)
        if type == CFStringGetTypeID() { return .string(unsafeDowncast(raw, to: CFString.self) as String) }
        if type == CFBooleanGetTypeID() {
            return .bool(CFBooleanGetValue(unsafeDowncast(raw, to: CFBoolean.self)))
        }
        if type == CFNumberGetTypeID() {
            var number = 0.0
            let ok = CFNumberGetValue(unsafeDowncast(raw, to: CFNumber.self), .doubleType, &number)
            return ok ? .number(number) : .missing
        }
        return .missing
    }

    private static func elements(_ raw: CFTypeRef) -> [AXNode] {
        guard CFGetTypeID(raw) == CFArrayGetTypeID() else { return [] }
        let items = unsafeDowncast(raw, to: CFArray.self) as [AnyObject]
        return items.compactMap { item in
            guard CFGetTypeID(item) == AXUIElementGetTypeID() else { return nil }
            return AXNode(AXElementHandle(element: unsafeDowncast(item, to: AXUIElement.self)))
        }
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
        case .frame: kAXPositionAttribute
        case .enabled: kAXEnabledAttribute
        case .focused: kAXFocusedAttribute
        case .selected: kAXSelectedAttribute
        case .expanded: kAXExpandedAttribute
        case .children: kAXChildrenAttribute
        case .visibleRows: kAXVisibleRowsAttribute
        }
    }
}
