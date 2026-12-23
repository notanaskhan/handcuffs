import Foundation
import HCAccess
import HCInput

/// vision-p2 (ADR 0076): one bounded, read-only AX pass over an app's focused window: its title, a browser's
/// address text (a text field in the toolbar, never page content), the labels of toolbar elements outside any
/// web area (for the private-window check), and the labelled controls with their centres (the screen
/// context). At most `maxNodes` nodes, `maxDepth` levels and `budgetSeconds`; never a value of a secure field;
/// no writes. Every text it returns is untrusted screen data.
struct CuWindowReader: Sendable {
    static let maxNodes = 300
    static let maxDepth = 12
    static let maxChildren = 60
    static let budgetSeconds = 0.06

    struct Pass: Equatable, Sendable {
        var title: String?
        var address: String?
        var toolbarLabels: [String] = []
        var controls: [CuRawControl] = []
    }

    let ax: RealAXPressBackend
    let clock: @Sendable () -> Double

    private struct Item {
        let node: AXNode
        let depth: Int
        let inWeb: Bool
        let inToolbar: Bool
    }

    func read(pid: Int32) -> Pass? {
        let app = ax.application(pid: pid)
        try? ax.setTimeout(app, seconds: Self.budgetSeconds)
        guard let window = (try? ax.linked(app, .focusedWindow)).flatMap({ $0 }) else { return nil }
        try? ax.setTimeout(window, seconds: Self.budgetSeconds)
        let deadline = clock() + Self.budgetSeconds
        var pass = Pass(title: text(window, .title, 200))
        var queue = [Item(node: window, depth: 0, inWeb: false, inToolbar: false)]
        var seen = 0
        while !queue.isEmpty, seen < Self.maxNodes, clock() < deadline {
            let item = queue.removeFirst()
            seen += 1
            // vision-speed (ADR 0077): a messaging timeout is per element, so a child read on a busy app (a
            // page still loading) could block for the 6 s system default; bound every node by what's left.
            try? ax.setTimeout(item.node, seconds: max(0.01, deadline - clock()))
            let role = text(item.node, .role, 64) ?? ""
            let inWeb = item.inWeb || role == "AXWebArea"
            let inToolbar = item.inToolbar || role == "AXToolbar"
            let label = text(item.node, .title, 80) ?? text(item.node, .description, 80)
            if !inWeb, inToolbar {
                if let label { pass.toolbarLabels.append(label) }
                if pass.address == nil, role == "AXTextField" || role == "AXComboBox",
                    let value = text(item.node, .value, 2048), CuContext.urlSummary(value) != nil
                {
                    pass.address = value
                }
            }
            if let label, CuContext.controlRoles.contains(role), let center = center(item.node) {
                pass.controls.append(CuRawControl(role: role, label: label, center: center))
            }
            guard item.depth < Self.maxDepth, role != "AXSecureTextField" else { continue }
            let children = (try? ax.attributeValues(item.node, .children, max: Self.maxChildren)).flatMap {
                $0
            }
            for child in children ?? [] {
                queue.append(Item(node: child, depth: item.depth + 1, inWeb: inWeb, inToolbar: inToolbar))
            }
        }
        return pass
    }

    private func text(_ node: AXNode, _ attr: AXAttr, _ max: Int) -> String? {
        if case .string(let value)? = try? ax.attribute(node, attr, maxScalars: max), !value.isEmpty {
            return value
        }
        return nil
    }

    private func center(_ node: AXNode) -> InputPoint? {
        guard case .point(let x, let y)? = try? ax.attribute(node, .position, maxScalars: 0),
            case .size(let w, let h)? = try? ax.attribute(node, .size, maxScalars: 0),
            x.isFinite, y.isFinite, w.isFinite, h.isFinite, w > 0, h > 0
        else { return nil }
        return InputPoint(x: x + w / 2, y: y + h / 2)
    }
}

/// vision-p2: the private-window answer per pid, kept for one second (every `screen`, `hit_test` and `input`
/// asks; one AX pass per second per browser at most).
final class PrivateWindowCache: @unchecked Sendable {
    static let ttlNs: Int64 = 1_000_000_000
    private let lock = NSLock()
    private var answers: [Int32: (Int64, Bool)] = [:]

    func answer(pid: Int32, now: Int64, compute: () -> Bool) -> Bool {
        if let (at, value) = lock.withLock({ answers[pid] }), now - at < Self.ttlNs { return value }
        let value = compute()
        lock.withLock {
            if answers.count > 32 { answers.removeAll() }
            answers[pid] = (now, value)
        }
        return value
    }
}
