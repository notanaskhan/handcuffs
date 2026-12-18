import Foundation
import HCAccess

/// JSON form of a synthetic tree for `FakeAXBackend`:
/// `{"windows": [node, ...], "focusedElement": "<id>"}` (the app's `AXFocusedUIElement`, optional), where a
/// node is
/// `{"id", "role", "subrole", "title", "description", "help", "value": string|bool|number,
///   "frame": [x, y, w, h], "enabled", "focused", "selected", "expanded", "settable": bool,
///   "faults": {"<attr>": "throw"|"missing"}, "children": [node, ...]}` (every key optional).
struct FakeAXTree: Decodable {
    let windows: [FakeAXNodeSpec]
    let focusedElement: String?
}

struct FakeAXNodeSpec: Decodable {
    let id: String?
    let role: String?
    let subrole: String?
    let title: String?
    let description: String?
    let help: String?
    let value: FakeAXValueSpec?
    let frame: [Double]?
    let enabled: Bool?
    let focused: Bool?
    let selected: Bool?
    let expanded: Bool?
    let settable: Bool?
    let faults: [String: FakeAXBackend.Fault]?
    let children: [FakeAXNodeSpec]?
}

enum FakeAXValueSpec: Decodable {
    case string(String)
    case bool(Bool)
    case number(Double)

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if let flag = try? container.decode(Bool.self) {
            self = .bool(flag)
        } else if let number = try? container.decode(Double.self) {
            self = .number(number)
        } else {
            self = .string(try container.decode(String.self))
        }
    }

    var attrValue: AXAttrValue {
        switch self {
        case .string(let text): .string(text)
        case .bool(let flag): .bool(flag)
        case .number(let number): .number(number)
        }
    }
}

public struct FakeAXTreeError: Error, Equatable, Sendable {
    public let message: String
}

extension FakeAXBackend {
    /// Loads a tree from JSON (see `FakeAXTree` for the format).
    public convenience init(json: Data) throws {
        self.init()
        let tree = try JSONDecoder().decode(FakeAXTree.self, from: json)
        for window in tree.windows {
            try load(window, under: nil)
        }
        if let id = tree.focusedElement {
            guard let index = index(of: id) else { throw FakeAXTreeError(message: "no element \(id)") }
            appFocused = index
        }
    }

    private func load(_ spec: FakeAXNodeSpec, under parent: Int?) throws {
        var element = Element(
            id: spec.id, role: spec.role, subrole: spec.subrole, title: spec.title,
            description: spec.description, help: spec.help, value: spec.value?.attrValue ?? .missing)
        if let frame = spec.frame {
            guard frame.count == 4 else { throw FakeAXTreeError(message: "frame needs 4 numbers") }
            element.frame = AXRect(x: frame[0], y: frame[1], width: frame[2], height: frame[3])
        }
        element.enabled = spec.enabled
        element.focused = spec.focused
        element.selected = spec.selected
        element.expanded = spec.expanded
        element.valueSettable = spec.settable ?? false
        for (name, fault) in spec.faults ?? [:] {
            guard let attr = AXAttr(rawValue: name) else {
                throw FakeAXTreeError(message: "unknown attr \(name)")
            }
            element.faults[attr] = fault
        }
        let index = add(element, under: parent)
        for child in spec.children ?? [] {
            try load(child, under: index)
        }
    }
}
