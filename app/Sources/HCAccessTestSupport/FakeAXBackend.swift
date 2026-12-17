import Foundation
import HCAccess

/// In-memory accessibility tree for tests. Synthetic data only, never real user content. Lives in the
/// HCAccessTestSupport target, which only test targets depend on (F024).
/// Nodes live in a flat table so tests can build chains, wide trees and cycles; every
/// `attribute` / `isSettable` call is logged so tests can assert what was (never) requested.
public final class FakeAXBackend: AXBackend {
    /// A failure injected on one attribute of one node.
    public enum Fault: String, Decodable, Sendable {
        /// The call throws (a failed AX call).
        case `throw`
        /// The call returns `.missing` (unsupported / no value).
        case missing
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
        public var expanded: Bool?
        public var valueSettable = false
        /// Throws from `isSettable` when set to `.throw`.
        public var settableFault: Fault?
        public var faults: [AXAttr: Fault] = [:]
        /// Raw values returned as-is (e.g. a non-string role); checked after faults, before the typed fields.
        public var raw: [AXAttr: AXAttrValue] = [:]
        public var children: [Int] = []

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

    struct Handle: AXNodeHandle {
        let index: Int
    }

    public private(set) var elements: [Element] = []
    public private(set) var requests: [Request] = []
    public var windows: [Int] = []
    public var windowsFault: Fault?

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

    public func node(_ index: Int) -> AXNode {
        AXNode(Handle(index: index))
    }

    public func requested(_ attr: AXAttr, at index: Int) -> Bool {
        requests.contains(Request(index: index, attr: attr))
    }

    // MARK: AXBackend

    public func rootWindows(pid: pid_t) throws -> [AXNode] {
        switch windowsFault {
        case .throw?: throw AXBackendError(code: -25204)
        case .missing?: return []
        case nil: return windows.map(node)
        }
    }

    public func attribute(_ node: AXNode, _ name: AXAttr) throws -> AXAttrValue {
        let index = try resolve(node)
        requests.append(Request(index: index, attr: name))
        let element = elements[index]
        switch element.faults[name] {
        case .throw?: throw AXBackendError(code: -25204)
        case .missing?: return .missing
        case nil: return element.raw[name] ?? Self.read(element, name, node: self.node)
        }
    }

    public func isSettable(_ node: AXNode, _ name: AXAttr) throws -> Bool {
        let index = try resolve(node)
        requests.append(Request(index: index, attr: name))
        if elements[index].settableFault == .throw { throw AXBackendError(code: -25204) }
        return name == .value && elements[index].valueSettable
    }

    private func resolve(_ node: AXNode) throws -> Int {
        guard let handle = node.handle(as: Handle.self), elements.indices.contains(handle.index) else {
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
        case .frame: return element.frame.map(AXAttrValue.rect) ?? .missing
        case .enabled: return flag(element.enabled)
        case .focused: return flag(element.focused)
        case .selected: return flag(element.selected)
        case .expanded: return flag(element.expanded)
        case .children: return .nodes(element.children.map(node))
        case .visibleRows: return .missing
        }
    }
}
