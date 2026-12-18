import Foundation

/// F057: the bounded reads behind `ReadBack.take` (one instance per snapshot). Every IPC call goes through `call`, which checks the stop
/// flag and the budget first; a timed-out call (kAXErrorCannotComplete) ends the snapshot. Each element
/// reference gets the walk's per-call messaging timeout before its first read (a local call).
final class ReadBackReader<Backend: AXPressBackend> {
    typealias Field = ReadBack.Field

    enum Outcome<T> {
        case ok(T)
        case failed(invalid: Bool)
    }

    let backend: Backend
    let deadline: Int64
    let nowNs: () -> Int64
    let isCancelled: () -> Bool
    private(set) var stopped = false

    init(backend: Backend, deadline: Int64, nowNs: @escaping () -> Int64, isCancelled: @escaping () -> Bool) {
        self.backend = backend
        self.deadline = deadline
        self.nowNs = nowNs
        self.isCancelled = isCancelled
    }

    func call<T>(_ body: () throws -> T) -> Outcome<T> {
        if stopped { return .failed(invalid: false) }
        if isCancelled() || nowNs() >= deadline {
            stopped = true
            return .failed(invalid: false)
        }
        do {
            return .ok(try body())
        } catch let error as AXBackendError {
            if error.isTimeout { stopped = true }
            return .failed(invalid: error.isInvalidElement)
        } catch {
            return .failed(invalid: false)
        }
    }

    func timed(_ node: AXNode) {
        try? backend.setTimeout(node, seconds: WalkLimits.defaultCallTimeout)
    }

    func value(_ node: AXNode, _ attr: AXAttr) -> Outcome<Field<AXAttrValue>> {
        switch call({ try backend.attribute(node, attr, maxScalars: ReadBack.textScalars) }) {
        case .ok(.missing): .ok(.missing)
        case .ok(.nodes): .ok(.unknown)
        case .ok(let value): .ok(.value(value))
        case .failed(let invalid): .failed(invalid: invalid)
        }
    }

    func text(_ node: AXNode, _ attr: AXAttr) -> Outcome<Field<String>> {
        switch value(node, attr) {
        case .ok(.value(.string(let text))): .ok(.value(text))
        case .ok(.missing): .ok(.missing)
        case .ok: .ok(.unknown)
        case .failed(let invalid): .failed(invalid: invalid)
        }
    }

    func count(_ node: AXNode, _ attr: AXAttr) -> Outcome<Field<Int>> {
        switch call({ try backend.attributeCount(node, attr) }) {
        case .ok(let count): .ok(count.map { .value($0) } ?? .missing)
        case .failed(let invalid): .failed(invalid: invalid)
        }
    }

    func link(_ node: AXNode, _ link: AXLink) -> Field<AXNode> {
        switch call({ try backend.linked(node, link) }) {
        case .ok(let found): found.map { .value($0) } ?? .missing
        case .failed: .unknown
        }
    }

    // MARK: parts

    /// The target's fields. An invalid-element answer on any of them marks the target gone and stops.
    func readTarget(_ target: AXNode, into shot: inout ReadBack.Snapshot, withActions: Bool) {
        timed(target)
        func keep<T>(_ outcome: Outcome<Field<T>>, _ gone: inout Bool) -> Field<T> {
            switch outcome {
            case .ok(let field): return field
            case .failed(let invalid):
                if invalid { gone = true }
                return .unknown
            }
        }
        var gone = false
        shot.role = keep(text(target, .role), &gone)
        shot.subrole = keep(text(target, .subrole), &gone)
        shot.enabled = keep(value(target, .enabled), &gone)
        if withActions {
            shot.actions = keep(actionNames(target), &gone)
            shot.identifier = keep(identifier(target), &gone)
        }
        shot.title = keep(value(target, .title), &gone)
        shot.description = keep(value(target, .description), &gone)
        if withActions, ReadBack.label(shot) == nil {
            shot.help = keep(value(target, .help), &gone)
        }
        if ReadBack.mayReadValue(role: shot.role, subrole: shot.subrole) {
            shot.value = keep(value(target, .value), &gone)
        } else {
            shot.value = shot.role.isUnknown || shot.subrole.isUnknown ? .unknown : .missing
        }
        shot.selected = keep(value(target, .selected), &gone)
        shot.expanded = keep(value(target, .expanded), &gone)
        shot.childCount = keep(count(target, .children), &gone)
        shot.targetGone = gone
    }

    private func identifier(_ node: AXNode) -> Outcome<Field<String>> {
        switch call({ try backend.identifier(of: node) }) {
        case .ok(let id): .ok(id.map { .value($0) } ?? .missing)
        case .failed(let invalid): .failed(invalid: invalid)
        }
    }

    private func actionNames(_ node: AXNode) -> Outcome<Field<[String]>> {
        switch call({ try backend.actionNames(of: node) }) {
        case .ok(let names): .ok(names.map { .value($0) } ?? .missing)
        case .failed(let invalid): .failed(invalid: invalid)
        }
    }

    func readWindow(of target: AXNode, into shot: inout ReadBack.Snapshot) {
        switch link(target, .window) {
        case .value(let window):
            timed(window)
            shot.windowTitle = field(value(window, .title))
            shot.windowChildren = field(count(window, .children))
        case .missing:
            shot.windowTitle = .missing
            shot.windowChildren = .missing
        case .unknown:
            break
        }
    }

    func readApp(pid: Int32, into shot: inout ReadBack.Snapshot) {
        let app = backend.application(pid: pid)
        timed(app)
        switch call({ try backend.rootWindowCount(of: app) }) {
        case .ok(let count): shot.windowCount = count.map { .value($0) } ?? .missing
        case .failed: shot.windowCount = .unknown
        }
        shot.focusedWindow = link(app, .focusedWindow)
        switch call({ try backend.focusedElement(of: app) }) {
        case .ok(let found): shot.focus = found.map { .value($0) } ?? .missing
        case .failed: shot.focus = .unknown
        }
    }

    /// The `maxSiblings` siblings nearest the target, alternating before and after it. With `withHints` (S0
    /// only, LOW-3) the parent's subrole and identifier are read first.
    func readNeighbours(of target: AXNode, into shot: inout ReadBack.Snapshot, withHints: Bool) {
        if withHints {
            shot.parentSubrole = .unknown
            shot.parentIdentifier = .unknown
        }
        let parent: AXNode
        switch link(target, .parent) {
        case .value(let found): parent = found
        case .missing:
            shot.siblingCount = .missing
            if withHints {
                shot.parentSubrole = .missing
                shot.parentIdentifier = .missing
            }
            return
        case .unknown: return
        }
        timed(parent)
        if withHints {
            shot.parentSubrole = field(text(parent, .subrole))
            shot.parentIdentifier = field(identifier(parent))
        }
        let list: [AXNode]
        switch call({ try backend.attributeValues(parent, .children, max: ReadBack.maxChildren + 1) }) {
        case .ok(let found?): list = found
        case .ok(nil):
            shot.siblingCount = .missing
            return
        case .failed: return
        }
        shot.siblingCount = .value(min(list.count, ReadBack.maxChildren + 1))
        guard let index = list.prefix(ReadBack.maxChildren).firstIndex(of: target) else {
            shot.neighboursCapped = true
            return
        }
        let order = Self.nearest(index, count: min(list.count, ReadBack.maxChildren))
        shot.neighboursCapped = list.count - 1 > ReadBack.maxSiblings
        for at in order.prefix(ReadBack.maxSiblings) {
            shot.siblings.append(sibling(list[at]))
        }
    }

    /// Indices of the other children, nearest first: index-1, index+1, index-2, index+2, ...
    static func nearest(_ index: Int, count: Int) -> [Int] {
        var order: [Int] = []
        var step = 1
        while index - step >= 0 || index + step < count {
            if index - step >= 0 { order.append(index - step) }
            if index + step < count { order.append(index + step) }
            step += 1
        }
        return order
    }

    private func sibling(_ node: AXNode) -> ReadBack.Sibling {
        timed(node)
        var sibling = ReadBack.Sibling()
        sibling.role = field(text(node, .role))
        sibling.subrole = field(text(node, .subrole))
        if sibling.role.isUnknown || sibling.subrole.isUnknown { return sibling }
        if case .value(let role) = sibling.role, role == "AXStaticText" {
            if ReadBack.mayReadValue(role: sibling.role, subrole: sibling.subrole) {
                sibling.text = field(value(node, .value))
            } else {
                sibling.text = .missing
            }
            return sibling
        }
        let secure: Bool
        if case .value(let role) = sibling.role {
            if case .value(let subrole) = sibling.subrole {
                secure = SecureGuard.isSecure(role: role, subrole: subrole)
            } else {
                secure = SecureGuard.isSecure(role: role, subrole: nil)
            }
        } else {
            secure = false
        }
        sibling.text = secure ? .missing : field(value(node, .title))
        return sibling
    }

    private func field<T>(_ outcome: Outcome<Field<T>>) -> Field<T> {
        if case .ok(let field) = outcome { return field }
        return .unknown
    }
}
