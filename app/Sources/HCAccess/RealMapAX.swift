import ApplicationServices
import Foundation

// Live map (docs/engine/plan.md § 10.1). Compiled and type-checked; never called by tests (it needs the
// Accessibility permission). Read-only. Docs (checked 2026-12-25, macOS 27 SDK HIServices headers):
// - AXUIElementSetMessagingTimeout per element reference (an element's timeout covers only it). Not on the
//   system-wide element: that would change every AX call of this process, the stop path's included
//   (BringForwardScan); so every element this reader touches gets its own timeout (§ 10.1's Must adapted).
//   https://developer.apple.com/documentation/applicationservices/1459345-axuielementsetmessagingtimeout
// - AXUIElementCopyMultipleAttributeValues (options 0: a failed attribute holds an AXValue of
//   kAXValueAXErrorType instead of stopping the call).
//   https://developer.apple.com/documentation/applicationservices/1462064-axuielementcopymultipleattributevalues
// - AXUIElementCopyParameterizedAttributeValue with "AXUIElementsForSearchPredicate" (WebKit and Chromium):
//   AXSearchKey [keys], AXDirection, AXVisibleOnly, AXResultsLimit, AXSearchText.
// - v1.29 native map (checked 2026-12-26, same headers): kAXMenuBarAttribute on the app element,
//   AXUIElementGetAttributeValueCount (kAXRowsAttribute), AXUIElementCopyAttributeValues (kAXVisibleRowsAttribute),
//   and the menu item key attributes kAXMenuItemCmdChar / CmdModifiers / CmdVirtualKey (read through
//   `attribute`). https://developer.apple.com/documentation/applicationservices/1459066-axuielementgetattributevaluecount
public struct RealMapAX: MapAX {
    static let names: [String] = [
        kAXRoleAttribute, kAXSubroleAttribute, kAXTitleAttribute, kAXDescriptionAttribute,
        kAXPositionAttribute,
        kAXSizeAttribute, kAXEnabledAttribute, kAXFocusedAttribute, kAXSelectedAttribute,
        kAXExpandedAttribute,
        kAXURLAttribute,
    ]
    static let labelCap = 120

    public init() {}

    static let perElementTimeout: Float = 0.25
    static func element(_ node: AXNode) -> AXUIElement? {
        guard let element = node.handle(as: AXElementHandle.self)?.element else { return nil }
        _ = AXUIElementSetMessagingTimeout(element, perElementTimeout)
        return element
    }
    static func node(_ element: AXUIElement) -> AXNode { AXNode(AXElementHandle(element: element)) }

    static func asElement(_ value: CFTypeRef?) -> AXUIElement? {
        guard let value, CFGetTypeID(value) == AXUIElementGetTypeID() else { return nil }
        return unsafeDowncast(value, to: AXUIElement.self)
    }

    /// Per-element timeouts instead (see the header): every element read through `element(_:)` gets it.
    public func setGlobalTimeout(_ seconds: Double) {}

    public func application(pid: Int32) -> AXNode { Self.node(AXUIElementCreateApplication(pid)) }

    public func wake(_ app: AXNode) -> Bool {
        guard let element = Self.element(app) else { return false }
        var role: CFTypeRef?
        return AXUIElementCopyAttributeValue(element, kAXRoleAttribute as CFString, &role) == .success
    }

    func linked(_ node: AXNode, _ name: String) -> AXNode? {
        guard let element = Self.element(node) else { return nil }
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success,
            let found = Self.asElement(value)
        else { return nil }
        return Self.node(found)
    }

    public func focusedWindow(_ app: AXNode) -> AXNode? {
        linked(app, kAXFocusedWindowAttribute) ?? linked(app, kAXMainWindowAttribute)
    }

    public func read(_ node: AXNode) -> MapRead {
        guard let element = Self.element(node) else { return .gone }
        var raw: CFArray?
        let status = AXUIElementCopyMultipleAttributeValues(element, Self.names as CFArray, [], &raw)
        switch status {
        case .success: break
        case .invalidUIElement: return .gone
        case .cannotComplete: return .busy
        default: return .gone
        }
        guard let values = raw as? [AnyObject], values.count == Self.names.count else { return .gone }
        // a per-attribute error (options 0) arrives as an AXValue of kAXValueAXErrorType: invalid element there
        if let first = values.first, CFGetTypeID(first) == AXValueGetTypeID() {
            var code = AXError.success
            if AXValueGetType(unsafeDowncast(first, to: AXValue.self)) == .axError,
                AXValueGetValue(unsafeDowncast(first, to: AXValue.self), .axError, &code),
                code == .invalidUIElement || code == .cannotComplete
            {
                return code == .cannotComplete ? .busy : .gone
            }
        }
        func text(_ i: Int, _ cap: Int) -> String? {
            guard let s = values[i] as? String, !s.isEmpty else { return nil }
            return String(s.unicodeScalars.prefix(cap).map(Character.init))
        }
        func flag(_ i: Int) -> Bool? {
            guard CFGetTypeID(values[i]) == CFBooleanGetTypeID() else { return nil }
            return (values[i] as? Bool)
        }
        var frame: AXRect?
        if let p = Self.point(values[4]), let s = Self.size(values[5]) {
            frame = AXRect(x: p.x, y: p.y, width: s.width, height: s.height)
        }
        var url: String?
        if CFGetTypeID(values[10]) == CFURLGetTypeID() {
            url = String((unsafeDowncast(values[10], to: CFURL.self) as URL).absoluteString.prefix(2048))
        } else if let s = values[10] as? String {
            url = String(s.prefix(2048))
        }
        return MapRead(
            role: text(0, 64), subrole: text(1, 64), title: text(2, Self.labelCap),
            description: text(3, Self.labelCap), frame: frame, enabled: flag(6), focused: flag(7),
            selected: flag(8), expanded: flag(9), url: url)
    }

    public func value(_ node: AXNode, max: Int) -> String? {
        guard let element = Self.element(node) else { return nil }
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, kAXValueAttribute as CFString, &value) == .success,
            let value
        else { return nil }
        if let s = value as? String { return String(s.unicodeScalars.prefix(max).map(Character.init)) }
        if let n = value as? NSNumber, CFGetTypeID(value) != CFBooleanGetTypeID() { return n.stringValue }
        if CFGetTypeID(value) == CFBooleanGetTypeID() { return (value as? Bool) == true ? "1" : "0" }
        return nil
    }

    public func children(_ node: AXNode, max: Int) -> [AXNode]? {
        guard let element = Self.element(node) else { return nil }
        var raw: CFArray?
        guard
            AXUIElementCopyAttributeValues(element, kAXChildrenAttribute as CFString, 0, max, &raw)
                == .success,
            let list = raw as? [AnyObject]
        else { return nil }
        return list.compactMap { Self.asElement($0 as CFTypeRef).map(Self.node) }
    }

    public func parent(_ node: AXNode) -> AXNode? { linked(node, kAXParentAttribute) }

    public func actions(_ node: AXNode) -> [String]? {
        guard let element = Self.element(node) else { return nil }
        var names: CFArray?
        guard AXUIElementCopyActionNames(element, &names) == .success else { return nil }
        return (names as? [String]).map { Array($0.prefix(32)) }
    }

    public func search(_ root: AXNode, keys: [MapSearchKey], text: String?, visibleOnly: Bool, limit: Int)
        -> [AXNode]?
    {
        guard let element = Self.element(root), !keys.isEmpty else { return nil }
        var query: [String: Any] = [
            "AXSearchKey": keys.map(\.rawValue), "AXDirection": "AXDirectionNext",
            "AXVisibleOnly": visibleOnly, "AXResultsLimit": limit,
        ]
        if let text { query["AXSearchText"] = text }
        var out: CFTypeRef?
        let status = AXUIElementCopyParameterizedAttributeValue(
            element, "AXUIElementsForSearchPredicate" as CFString, query as CFDictionary, &out)
        guard status == .success, let list = out as? [AnyObject] else { return nil }
        return list.prefix(limit).compactMap { Self.asElement($0 as CFTypeRef).map(Self.node) }
    }

    /// The one focus reader (RealAXBackend.focusedElement; FocusTests: one source of truth).
    public func focused(_ app: AXNode) -> AXNode? {
        (try? RealAXBackend().focusedElement(of: app)).flatMap { $0 }
    }

    public func loadingProgress(_ area: AXNode) -> Double? {
        guard let element = Self.element(area) else { return nil }
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, "AXLoadingProgress" as CFString, &value) == .success,
            let n = value as? NSNumber
        else { return nil }
        return n.doubleValue
    }

    public func attribute(_ node: AXNode, _ name: String, max: Int) -> String? {
        guard let element = Self.element(node) else { return nil }
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success, let value else {
            return nil
        }
        if CFGetTypeID(value) == CFBooleanGetTypeID() { return (value as? Bool) == true ? "1" : "0" }
        if let s = value as? String { return String(s.unicodeScalars.prefix(max).map(Character.init)) }
        if let n = value as? NSNumber { return n.stringValue }
        if CFGetTypeID(value) == AXValueGetTypeID() {
            let ax = unsafeDowncast(value, to: AXValue.self)
            var range = CFRange()
            if AXValueGetType(ax) == .cfRange, AXValueGetValue(ax, .cfRange, &range) {
                return "\(range.location),\(range.length)"
            }
        }
        return nil
    }

    public func busy(_ area: AXNode) -> Bool {
        guard let element = Self.element(area) else { return false }
        func flag(_ name: String) -> Bool? {
            var value: CFTypeRef?
            guard AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success else {
                return nil
            }
            return (value as? NSNumber)?.boolValue
        }
        return flag("AXElementBusy") == true || flag("AXLoaded") == false
    }

    public func menuBar(_ app: AXNode) -> AXNode? { linked(app, kAXMenuBarAttribute) }

    public func count(_ node: AXNode, _ name: String) -> Int? {
        guard let element = Self.element(node) else { return nil }
        var n: CFIndex = 0
        guard AXUIElementGetAttributeValueCount(element, name as CFString, &n) == .success else { return nil }
        return Int(n)
    }

    public func nodes(_ node: AXNode, _ name: String, max: Int) -> [AXNode]? {
        guard let element = Self.element(node) else { return nil }
        var raw: CFArray?
        guard AXUIElementCopyAttributeValues(element, name as CFString, 0, max, &raw) == .success,
            let list = raw as? [AnyObject]
        else { return nil }
        return list.compactMap { Self.asElement($0 as CFTypeRef).map(Self.node) }
    }

    static func point(_ value: AnyObject) -> CGPoint? {
        guard CFGetTypeID(value) == AXValueGetTypeID() else { return nil }
        let ax = unsafeDowncast(value, to: AXValue.self)
        var p = CGPoint.zero
        return AXValueGetType(ax) == .cgPoint && AXValueGetValue(ax, .cgPoint, &p) ? p : nil
    }

    static func size(_ value: AnyObject) -> CGSize? {
        guard CFGetTypeID(value) == AXValueGetTypeID() else { return nil }
        let ax = unsafeDowncast(value, to: AXValue.self)
        var s = CGSize.zero
        return AXValueGetType(ax) == .cgSize && AXValueGetValue(ax, .cgSize, &s) ? s : nil
    }
}
