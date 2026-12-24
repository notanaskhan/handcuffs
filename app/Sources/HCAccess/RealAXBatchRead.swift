import ApplicationServices
import Foundation

/// click-identity (ADR 0082): one element's identity facts in one IPC call (never its value), for the pre-post re-find and the
/// "did anything change" snapshot. Read-only. Compiled, never called by tests (it needs Accessibility).
public struct AXBatchFacts: Sendable, Equatable {
    public var role: String?
    public var subrole: String?
    /// title, else description, else help (the hit facts' label rule)
    public var label: String?
    /// `kAXNumberOfCharactersAttribute` (a count, never the text): the change snapshot sees typing with it
    public var characters: Int?
    public var frame: AXRect?
    public var children: [AXNode]

    public init(
        role: String?, subrole: String?, label: String?, characters: Int?, frame: AXRect?, children: [AXNode]
    ) {
        self.role = role
        self.subrole = subrole
        self.label = label
        self.characters = characters
        self.frame = frame
        self.children = children
    }
}

// Docs (checked 2026-12-24, macOS 27 SDK HIServices AXUIElement.h and developer.apple.com):
// - AXUIElementCopyMultipleAttributeValues (macOS 10.4+): with options 0 each failed position holds an AXValue
//   of kAXValueAXErrorType (or CFNull) instead of stopping.
//   https://developer.apple.com/documentation/applicationservices/1462064-axuielementcopymultipleattributevalues
// - AXValueGetType / AXValueGetValue (kAXValueCGPointType, kAXValueCGSizeType).
//   https://developer.apple.com/documentation/applicationservices/1462086-axvaluegetvalue
// - AXUIElementCopyElementAtPosition, AXUIElementSetMessagingTimeout: see RealAXHitTest.
public struct RealAXBatchRead: Sendable {
    static let names: [String] = [
        kAXRoleAttribute, kAXSubroleAttribute, kAXTitleAttribute, kAXDescriptionAttribute, kAXHelpAttribute,
        kAXNumberOfCharactersAttribute, kAXPositionAttribute, kAXSizeAttribute, kAXChildrenAttribute,
    ]

    public init() {}

    /// The facts of `node` (at most `maxChildren` children), or nil when the element is gone or unreadable.
    public func read(_ node: AXNode, maxChildren: Int, timeout: Double) -> AXBatchFacts? {
        guard let element = node.handle(as: AXElementHandle.self)?.element else { return nil }
        _ = AXUIElementSetMessagingTimeout(element, Float(timeout))
        var raw: CFArray?
        guard AXUIElementCopyMultipleAttributeValues(element, Self.names as CFArray, [], &raw) == .success,
            let values = raw as? [AnyObject], values.count == Self.names.count
        else { return nil }
        func text(_ i: Int, _ cap: Int = 80) -> String? {
            guard let s = values[i] as? String, !s.isEmpty else { return nil }
            return String(s.unicodeScalars.prefix(cap).map(Character.init))
        }
        var frame: AXRect?
        if let p = Self.point(values[6]), let s = Self.size(values[7]) {
            frame = AXRect(x: p.x, y: p.y, width: s.width, height: s.height)
        }
        var children: [AXNode] = []
        if let list = values[8] as? [AnyObject] {
            for child in list.prefix(max(0, maxChildren))
            where CFGetTypeID(child) == AXUIElementGetTypeID() {
                children.append(AXNode(AXElementHandle(element: unsafeDowncast(child, to: AXUIElement.self))))
            }
        }
        let role = text(0, 64)
        guard role != nil || frame != nil else { return nil }
        return AXBatchFacts(
            role: role, subrole: text(1, 64), label: text(2) ?? text(3) ?? text(4),
            characters: (values[5] as? NSNumber)?.intValue, frame: frame, children: children)
    }

    /// The element of `pid` at the point and up to `depth` ancestors, nearest first (`kAXParentAttribute`).
    public func chain(pid: Int32, x: Double, y: Double, depth: Int, timeout: Double) -> [AXNode] {
        guard let hit = RealAXHitTest().element(pid: pid, x: x, y: y, timeout: timeout),
            var element = hit.handle(as: AXElementHandle.self)?.element
        else { return [] }
        var out = [hit]
        for _ in 0..<max(0, depth) {
            var value: CFTypeRef?
            guard AXUIElementCopyAttributeValue(element, kAXParentAttribute as CFString, &value) == .success,
                let value, CFGetTypeID(value) == AXUIElementGetTypeID()
            else { break }
            element = unsafeDowncast(value, to: AXUIElement.self)
            _ = AXUIElementSetMessagingTimeout(element, Float(timeout))
            out.append(AXNode(AXElementHandle(element: element)))
        }
        return out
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
