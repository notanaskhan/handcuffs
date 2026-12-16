import Foundation

/// Budgeted backend calls and the walk's stop rules (F023). Every backend call the walk makes goes through
/// `call`, which checks the budget first and stops the walk on the first timeout.
extension WalkSession {
    /// Runs one backend call. Before it: nil if stopped, or stop with `.budget` once the clock has reached
    /// the deadline. After it: a thrown failure counts an error and yields nil; a timeout
    /// (kAXErrorCannotComplete) also stops the walk with `.timeout`.
    mutating func call<Value>(_ body: () throws -> Value) -> Value? {
        guard !stopped else { return nil }
        guard clock.now < deadline else {
            truncate(.budget, stop: true)
            return nil
        }
        do {
            return try body()
        } catch let error as AXBackendError where error.isTimeout {
            result.errors += 1
            truncate(.timeout, stop: true)
            return nil
        } catch {
            result.errors += 1
            return nil
        }
    }

    /// Marks the result truncated. A stopping reason overrides an earlier non-stopping one.
    mutating func truncate(_ reason: TruncReason, stop: Bool = false) {
        result.truncated = true
        if stop {
            stopped = true
            result.reason = reason
        } else if result.reason == nil {
            result.reason = reason
        }
    }

    /// Spends one visit (entered, rejected and duplicate nodes, and fallback candidates all count). False,
    /// and the walk stops with `.visitCap`, once the cap is spent.
    mutating func countVisit() -> Bool {
        guard visits < limits.maxVisits else {
            truncate(.visitCap, stop: true)
            return false
        }
        visits += 1
        return true
    }

    /// Sets the element's messaging timeout once, before its first read. False when it can't be set (the
    /// element is then never read) or the walk stopped.
    mutating func enter(_ node: AXNode) -> Bool {
        if timed.contains(node) { return true }
        let backend = self.backend
        let seconds = limits.callTimeout
        guard call({ try backend.setTimeout(node, seconds: seconds) }) != nil else { return false }
        timed.insert(node)
        return true
    }

    /// The app's windows, cut at `maxChildren` (a cut is flagged `.cap`).
    mutating func windows(of app: AXNode) -> [AXNode]? {
        let backend = self.backend
        let max = limits.maxChildren
        guard let list = call({ try backend.rootWindows(of: app, max: max) }) else { return nil }
        return capped(list ?? AXNodeList(nodes: [], total: 0))
    }

    /// Up to `maxChildren` elements of an element-array attribute; nil when unsupported, failed or stopped.
    mutating func values(_ node: AXNode, _ attr: AXAttr) -> AXNodeList? {
        let backend = self.backend
        let max = limits.maxChildren
        return call({ try backend.attributeValues(node, attr, max: max) }) ?? nil
    }

    /// The list's nodes, never more than `maxChildren`; a cut list is flagged `.cap` (Rev 2.1).
    mutating func capped(_ list: AXNodeList) -> [AXNode] {
        let nodes = Array(list.nodes.prefix(limits.maxChildren))
        if list.total > nodes.count || list.nodes.count > nodes.count { truncate(.cap) }
        return nodes
    }

    /// Stamps the walk time from the walk clock and returns the result.
    mutating func finish() -> WalkResult {
        let (seconds, attoseconds) = start.duration(to: clock.now).components
        result.walkMicros = Int(seconds) * 1_000_000 + Int(attoseconds / 1_000_000_000_000)
        return result
    }
}
