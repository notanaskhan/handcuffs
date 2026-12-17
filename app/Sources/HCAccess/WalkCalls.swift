import Foundation

/// Budgeted backend calls and the walk's stop rules (F023). Every backend call the walk makes goes through
/// `call`, which checks the budget first and stops the walk on the first timeout.
extension WalkSession {
    /// Runs one backend call. Before it: nil if stopped, or stop with `.budget` once the clock has reached
    /// the deadline. After it: a thrown failure counts an error and yields nil; a timeout
    /// (kAXErrorCannotComplete) also stops the walk with `.timeout`.
    mutating func call<Value>(_ body: () throws -> Value) -> Value? {
        guard !stopped else { return nil }
        guard !isCancelled() else {  // F034: the stop latch, checked at the budget's points
            stopped = true
            result.cancelled = true
            return nil
        }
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

    /// Sets this reference's messaging timeout before its first read. Never skipped by equality: the
    /// timeout belongs to the reference, not to equal elements (AXUIElement.h: it "sets it only for that
    /// object, not for other accessibility objects that are equal to it"), and the call is local to our
    /// process. False when it can't be set (the reference is then never read) or the walk stopped.
    mutating func enter(_ node: AXNode) -> Bool {
        let backend = self.backend
        let seconds = limits.effectiveCallTimeout
        return call({ try backend.setTimeout(node, seconds: seconds) }) != nil
    }

    /// The app's windows, cut at `maxChildren` (a cut is flagged `.cap`). Count and copy are two calls,
    /// each behind its own budget check.
    mutating func windows(of app: AXNode) -> [AXNode]? {
        let backend = self.backend
        let list = counted(
            count: { try backend.rootWindowCount(of: app) },
            copy: { max in try backend.rootWindows(of: app, max: max) })
        return list.map { capped($0) }
    }

    /// The count of an element-array attribute: one budgeted call; nil when unsupported, failed or stopped.
    mutating func count(_ node: AXNode, _ attr: AXAttr) -> Int? {
        let backend = self.backend
        return call({ try backend.attributeCount(node, attr) }) ?? nil
    }

    /// Up to `maxChildren` elements of an element-array attribute and its total; nil when unsupported,
    /// failed or stopped. Count and copy are two calls, each behind its own budget check.
    mutating func values(_ node: AXNode, _ attr: AXAttr) -> AXNodeList? {
        let backend = self.backend
        return counted(
            count: { try backend.attributeCount(node, attr) },
            copy: { max in try backend.attributeValues(node, attr, max: max) })
    }

    /// Count, then (unless empty) copy at most `min(count, maxChildren)` elements.
    private mutating func counted(
        count: () throws -> Int?, copy: (Int) throws -> [AXNode]?
    ) -> AXNodeList? {
        guard let total = call(count) ?? nil else { return nil }
        let wanted = min(max(total, 0), limits.maxChildren)
        guard wanted > 0 else { return AXNodeList(nodes: [], total: max(total, 0)) }
        guard let nodes = call({ try copy(wanted) }) ?? nil else { return nil }
        let kept = Array(nodes.prefix(wanted))
        return AXNodeList(nodes: kept, total: max(total, nodes.count))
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
