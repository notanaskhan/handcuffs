import Foundation

/// Limits for the batch A activation probe (contract "Manual check, part A", Rev 2).
public struct ProbeLimits: Sendable, Equatable {
    public var attemptsPerRung = 3
    /// How long to watch for the target to come to the front; a landing at exactly this time counts.
    public var frontWait: Duration = .milliseconds(300)
    public var poll: Duration = .milliseconds(5)
    public var returnBudget: Duration = .milliseconds(200)
    public var settle: Duration = .milliseconds(100)
    public var gap: Duration = .seconds(2)
    /// The rungs to force, in order, `attemptsPerRung` times each. The tool adds the probe-only ones.
    public var rungs: [ProbeRung] = [.fromSource, .plain]

    public init() {}

    public static func valid(_ limits: ProbeLimits) -> Bool {
        !limits.rungs.isEmpty && Set(limits.rungs).count == limits.rungs.count
            && (1...5).contains(limits.attemptsPerRung) && limits.frontWait > .zero
            && limits.frontWait <= .milliseconds(300) && limits.poll > .zero
            && limits.poll <= .milliseconds(50)
            && limits.returnBudget > .zero && limits.returnBudget <= .milliseconds(500)
            && limits.settle >= .zero && limits.settle <= .milliseconds(200) && limits.gap >= .zero
            && limits.gap <= .seconds(5)
    }
}

/// Why a probe run stopped before its last attempt.
public enum ProbeStop: String, Error, Sendable, Equatable {
    case targetGone = "target_gone"
    case targetHidden = "target_hidden"
    case targetNotRegular = "target_not_regular"
    case targetFrontmost = "target_frontmost"
    case noHome = "no_home"
    case homeNotRegular = "home_not_regular"
    case userSwitched = "user_switched"
    case homeNotRestored = "home_not_restored"
}

/// One forced-rung attempt.
public struct ProbeAttempt: Sendable, Equatable {
    public var rung: ProbeRung
    /// What the activation call returned.
    public var returned: Bool
    /// Call → first time the target was frontmost (AX), if it was within `frontWait`.
    public var frontUs: Int64?
    public var restored: Bool
    /// Restore start → home frontmost; 0 when home was still frontmost; nil when not restored.
    public var returnUs: Int64?
    /// The target came to the front during settle and home was re-activated once.
    public var late: Bool
    public var home: FrontmostReport
    public var atFront: FrontmostReport
    public var after: FrontmostReport

    public var becameFront: Bool { frontUs != nil }
}

public struct ProbeRun: Sendable, Equatable {
    public var attempts: [ProbeAttempt]
    public var stop: ProbeStop?

    /// `both work`, `from_source works`, `plain works` or `neither works` (any attempt of a rung that brought
    /// the target to the front counts), prefixed with `incomplete (<stop>); so far: ` when the run stopped.
    public var verdict: String {
        let source = attempts.contains { $0.rung == .fromSource && $0.becameFront }
        let plain = attempts.contains { $0.rung == .plain && $0.becameFront }
        var base =
            source && plain
            ? "both work" : source ? "from_source works" : plain ? "plain works" : "neither works"
        for rung in [ProbeRung.axFrontmost, .workspaceOpen]
        where attempts.contains(where: { $0.rung == rung }) {
            let landed = attempts.contains { $0.rung == rung && $0.becameFront }
            base += "; \(rung.rawValue) \(landed ? "works" : "doesn't")"
        }
        return stop.map { "incomplete (\($0.rawValue)); so far: \(base)" } ?? base
    }
}

/// The batch A activation probe (ADR 0024): forces each rung on its own against one target and records
/// whether the target actually came to the front, then puts home back. Never fights the user: a third
/// `.regular` app in front stops the run. Pure: all OS access goes through the backend.
public struct ActivationProbe<Backend: ActivationBackend, C: Clock<Duration>> {
    private let backend: Backend
    private let clock: C
    private let pause: (Duration) -> Void
    private let limits: ProbeLimits
    /// The probe-only rungs' requests (target, home); only `hc-bring-check` supplies it. Without it, a
    /// probe-only rung makes no request and reports `returned=false`.
    private let extra: ((ProbeRung, Int32, Int32) -> Bool)?

    public init(
        backend: Backend, clock: C, pause: @escaping (Duration) -> Void, limits: ProbeLimits = ProbeLimits(),
        extra: ((ProbeRung, Int32, Int32) -> Bool)? = nil
    ) {
        self.backend = backend
        self.clock = clock
        self.pause = pause
        self.limits = limits
        self.extra = extra
    }

    /// Each of `limits.rungs` × attemptsPerRung (by default `from_source`, then `plain`), `gap` apart. The target's identity
    /// (bundle id and launch date) must stay the same across attempts.
    public func run(target: Int32) -> ProbeRun {
        var attempts: [ProbeAttempt] = []
        let first = backend.facts(pid: target)
        let rungs = limits.rungs.flatMap { Array(repeating: $0, count: limits.attemptsPerRung) }
        for (index, rung) in rungs.enumerated() {
            if index > 0 { pause(limits.gap) }
            switch preflight(target: target, first: first) {
            case .failure(let stop): return ProbeRun(attempts: attempts, stop: stop)
            case .success(let home):
                let (attempt, stop) = attempt(rung, target: target, home: home)
                attempts.append(attempt)
                if let stop { return ProbeRun(attempts: attempts, stop: stop) }
            }
        }
        return ProbeRun(attempts: attempts, stop: nil)
    }

    /// The target is live, the same process, shown and `.regular`; home is a live `.regular` app other than
    /// the target.
    private func preflight(target: Int32, first: ActivationFacts?) -> Result<Int32, ProbeStop> {
        guard let now = backend.facts(pid: target), let first, now.pid == target, !now.terminated,
            now.bundleID == first.bundleID, now.launchDate == first.launchDate
        else { return .failure(.targetGone) }
        if now.hidden { return .failure(.targetHidden) }
        if !now.regular { return .failure(.targetNotRegular) }
        guard let home = backend.frontmost() else { return .failure(.noHome) }
        if home == target { return .failure(.targetFrontmost) }
        guard let homeFacts = backend.facts(pid: home), homeFacts.pid == home, !homeFacts.terminated else {
            return .failure(.noHome)
        }
        return homeFacts.regular ? .success(home) : .failure(.homeNotRegular)
    }

    private func kind(home: Int32, target: Int32) -> FrontKind {
        FrontKind.classify(backend.frontmost(), home: home, target: target) { backend.facts(pid: $0) }
    }

    private func micros(since start: C.Instant) -> Int64 {
        let elapsed = start.duration(to: clock.now)
        return elapsed.components.seconds * 1_000_000 + elapsed.components.attoseconds / 1_000_000_000_000
    }

    private func attempt(_ rung: ProbeRung, target: Int32, home: Int32) -> (ProbeAttempt, ProbeStop?) {
        var result = ProbeAttempt(
            rung: rung, returned: false, frontUs: nil, restored: false, returnUs: nil, late: false,
            home: backend.report(), atFront: FrontmostReport(ax: nil, workspace: nil, window: nil),
            after: FrontmostReport(ax: nil, workspace: nil, window: nil))
        let start = clock.now
        if let ladder = rung.ladder {
            result.returned = backend.probe(pid: target, from: home, rung: ladder)
        } else {
            result.returned = extra?(rung, target, home) ?? false
        }
        var switched = false
        while start.duration(to: clock.now) < limits.frontWait {
            pause(limits.poll)
            switch kind(home: home, target: target) {
            case .target where start.duration(to: clock.now) <= limits.frontWait:
                result.frontUs = micros(since: start)
            case .other: switched = true
            default: break
            }
            if result.frontUs != nil || switched { break }
        }
        result.atFront = backend.report()
        if !switched { switched = !restore(&result, target: target, home: home) }
        result.after = backend.report()
        if switched { return (result, .userSwitched) }
        return (result, result.restored ? nil : .homeNotRestored)
    }

    /// Puts home back, then watches `settle` for a late landing. False when the user moved on.
    private func restore(_ result: inout ProbeAttempt, target: Int32, home: Int32) -> Bool {
        let start = clock.now
        switch kind(home: home, target: target) {
        case .home:
            result.restored = true
            result.returnUs = 0
        case .other: return false
        case .target, .unknown:
            _ = backend.activate(pid: home, from: target)
            while start.duration(to: clock.now) < limits.returnBudget {
                pause(limits.poll)
                switch kind(home: home, target: target) {
                case .home:
                    result.restored = true
                    result.returnUs = micros(since: start)
                case .other: return false
                default: break
                }
                if result.restored { break }
            }
        }
        guard result.restored else { return true }
        let settleStart = clock.now
        while settleStart.duration(to: clock.now) < limits.settle {
            pause(limits.poll)
            if !result.late, kind(home: home, target: target) == .target {
                result.late = true
                _ = backend.activate(pid: home, from: target)
            }
        }
        return true
    }

    /// One output line per attempt (no names, no titles: pids are labelled H/T/O).
    public static func line(_ attempt: ProbeAttempt, index: Int, home: Int32, target: Int32) -> String {
        func ms(_ us: Int64?) -> String { us.map { String($0 / 1000) } ?? "-" }
        return "probe rung=\(attempt.rung.rawValue) n=\(index) returned=\(attempt.returned) "
            + "became_front=\(attempt.becameFront) front_ms=\(ms(attempt.frontUs)) restored=\(attempt.restored) "
            + "return_ms=\(ms(attempt.returnUs)) late=\(attempt.late) "
            + "home=[\(attempt.home.describe(home: home, target: target))] "
            + "front=[\(attempt.atFront.describe(home: home, target: target))] "
            + "after=[\(attempt.after.describe(home: home, target: target))]"
    }
}
