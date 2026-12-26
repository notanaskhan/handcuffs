import ApplicationServices
import Foundation

// F057 (docs/sprints/F057.md, ADR 0040): the press and the read-back's extra reads. Compiled and type-checked;
// never called by tests (it needs the Accessibility permission). The walk's reads are delegated to the
// read-only `RealAXBackend`. Its one effect is `AXUIElementPerformAction(_, kAXPressAction)` (guardrail G-P1:
// the only perform call in app/Sources, no other action constant anywhere); it sets no attribute and never
// touches the system-wide element. Docs (checked 2026-12-18, macOS 27.3 SDK HIServices headers and
// developer.apple.com):
// - AXUIElementPerformAction (macOS 10.2+, not deprecated): kAXErrorCannotComplete "does not necessarily mean
//   that the function has failed"; callers never retry (a retry could press twice).
//   https://developer.apple.com/documentation/applicationservices/1462091-axuielementperformaction
// - kAXPressAction = "AXPress", "Simulate clicking the UIElement, such as a button" (AXActionConstants.h).
//   https://developer.apple.com/documentation/applicationservices/kaxpressaction
// - pointer-click (ADR 0071, checked 2026-12-23): kAXShowMenuAction ("Show a menu, such as a pop-up menu") and
//   kAXPickAction ("Select the UIElement, such as a menu item"), AXActionConstants.h; the ladder's rung 4.
//   https://developer.apple.com/documentation/applicationservices/kaxshowmenuaction
//   https://developer.apple.com/documentation/applicationservices/kaxpickaction
// - kAXIdentifierAttribute (AXAttributeConstants.h; F057 LOW-3: the _XCUI:CloseWindow family).
// - AXUIElementCopyActionNames, AXUIElementGetPid, kAXParentAttribute, kAXWindowAttribute,
//   kAXFocusedWindowAttribute (AXUIElement.h, AXAttributeConstants.h). The app's focused element comes from
//   RealAXBackend.focusedElement, the one reader (fix-focus-flag).
//   https://developer.apple.com/documentation/applicationservices/axuielement_h

public struct RealAXPressBackend: AXPressBackend, Sendable {
    private let base = RealAXBackend()
    /// At most this many action names, each at most `nameCap` UTF-16 units, are bridged.
    static let actionCap = 32
    static let nameCap = 64

    public init() {}

    // MARK: AXBackend (delegated, read-only)

    public func application(pid: pid_t) -> AXNode { base.application(pid: pid) }

    public func setTimeout(_ node: AXNode, seconds: Double) throws {
        try base.setTimeout(node, seconds: seconds)
    }

    public func rootWindowCount(of app: AXNode) throws -> Int? { try base.rootWindowCount(of: app) }

    public func rootWindows(of app: AXNode, max: Int) throws -> [AXNode]? {
        try base.rootWindows(of: app, max: max)
    }

    public func focusedElement(of app: AXNode) throws -> AXNode? { try base.focusedElement(of: app) }

    public func attributeCount(_ node: AXNode, _ name: AXAttr) throws -> Int? {
        try base.attributeCount(node, name)
    }

    public func attribute(_ node: AXNode, _ name: AXAttr, maxScalars: Int) throws -> AXAttrValue {
        try base.attribute(node, name, maxScalars: maxScalars)
    }

    public func attributeValues(_ node: AXNode, _ name: AXAttr, max: Int) throws -> [AXNode]? {
        try base.attributeValues(node, name, max: max)
    }

    public func isSettable(_ node: AXNode, _ name: AXAttr) throws -> Bool { try base.isSettable(node, name) }

    // MARK: AXPressBackend

    public func ownerPID(of node: AXNode) -> Int32? {
        guard let element = try? Self.element(node) else { return nil }
        var pid: pid_t = 0
        guard AXUIElementGetPid(element, &pid) == .success, pid > 0 else { return nil }
        return pid
    }

    public func actionNames(of node: AXNode) throws -> [String]? {
        var names: CFArray?
        let error = AXUIElementCopyActionNames(try Self.element(node), &names)
        switch error {
        case .success: break
        case .attributeUnsupported, .noValue, .actionUnsupported: return nil
        default: throw AXBackendError(code: error.rawValue)
        }
        guard let names else { return nil }
        var result: [String] = []
        for index in 0..<min(CFArrayGetCount(names), Self.actionCap) {
            guard let pointer = CFArrayGetValueAtIndex(names, index) else { continue }
            let item = Unmanaged<AnyObject>.fromOpaque(pointer).takeUnretainedValue()
            guard CFGetTypeID(item) == CFStringGetTypeID() else { continue }
            let name = unsafeDowncast(item, to: CFString.self)
            guard CFStringGetLength(name) <= Self.nameCap else { continue }
            result.append(name as String)
        }
        return result
    }

    public func identifier(of node: AXNode) throws -> String? {
        var value: CFTypeRef?
        let error = AXUIElementCopyAttributeValue(
            try Self.element(node), kAXIdentifierAttribute as CFString, &value)
        switch error {
        case .success: break
        case .attributeUnsupported, .noValue: return nil
        default: throw AXBackendError(code: error.rawValue)
        }
        guard let value, CFGetTypeID(value) == CFStringGetTypeID() else { return nil }
        let string = unsafeDowncast(value, to: CFString.self)
        guard CFStringGetLength(string) <= Self.nameCap else { return nil }
        return string as String
    }

    public func linked(_ node: AXNode, _ link: AXLink) throws -> AXNode? {
        let name =
            switch link {
            case .parent: kAXParentAttribute
            case .window: kAXWindowAttribute
            case .focusedWindow: kAXFocusedWindowAttribute
            case .minimizeButton: kAXMinimizeButtonAttribute
            }
        var value: CFTypeRef?
        let error = AXUIElementCopyAttributeValue(try Self.element(node), name as CFString, &value)
        switch error {
        case .success: break
        case .attributeUnsupported, .noValue: return nil
        default: throw AXBackendError(code: error.rawValue)
        }
        guard let value, CFGetTypeID(value) == AXUIElementGetTypeID() else { return nil }
        return AXNode(AXElementHandle(element: unsafeDowncast(value, to: AXUIElement.self)))
    }

    public func press(_ node: AXNode, _ action: AXActName) -> PressCode {
        guard let element = try? Self.element(node) else { return .other(AXError.illegalArgument.rawValue) }
        let name: String =
            switch action {
            case .press: kAXPressAction
            case .showMenu: kAXShowMenuAction  // pointer-click ladder rung 4 (ADR 0071)
            case .pick: kAXPickAction
            }
        return PressCode(code: AXUIElementPerformAction(element, name as CFString).rawValue)
    }

    private static func element(_ node: AXNode) throws -> AXUIElement {
        guard let handle = node.handle(as: AXElementHandle.self) else {
            throw AXBackendError(code: AXError.illegalArgument.rawValue)
        }
        return handle.element
    }
}
