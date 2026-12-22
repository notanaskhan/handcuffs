import Foundation
import HCProtocol
import HCReach

/// hc-bring-check's argument parsing: `[]`, `--live --probe`, `--live [--runs N] [--trace]` (N 1–5).
enum CheckArgs {
    static func parse(_ args: [String]) -> Mode? {
        if args.isEmpty { return .dryRun }
        if Set(args) == ["--live", "--probe"], args.count == 2 { return .probe }
        guard args.first == "--live" else { return nil }
        var runs = 1
        var trace = false
        var queue = false
        var rest = args.dropFirst()
        while let next = rest.popFirst() {
            switch next {
            case "--trace" where !trace: trace = true
            case "--queue" where !queue: queue = true
            case "--runs":
                guard let text = rest.popFirst(), let count = Int(text), (1...5).contains(count) else {
                    return nil
                }
                runs = count
            default: return nil
            }
        }
        return .runs(runs, trace: trace, queue: queue)
    }
}

/// Dev-only per-poll trace (contract Rev 7): what the engine saw, plus the raw facts behind it, so the Stage
/// Manager strip-to-stage timing can be measured live. Numbers and H/T/O/- labels only: no names, no titles.
struct CheckTrace {
    let workspace: RealWorkspace
    let activator: RealActivator
    let target: Int32
    let home: Int32

    func line(_ poll: BringForwardPoll) -> String {
        let windows = workspace.windows(pid: target) ?? []
        let visible = windows.filter { $0.layer == 0 && $0.onScreen && $0.bounds.w > 1 && $0.bounds.h > 1 }
        let frames = workspace.windowStates(pid: target, timeout: 0.050, budget: 0.050).compactMap(\.bounds)
        let stage = workspace.stageManagerActive().map { $0 ? "on" : "off" } ?? "unknown"
        let onStage = Reach.onStage(visible: visible.map(\.bounds), axFrames: frames)
        return
            "poll t_ms=\(ms(poll.elapsedUs)) deadline_ms=\(ms(poll.deadlineUs)) front=\(label(poll.front)) "
            + "reach=\(poll.reach.map { "\($0)" } ?? "-") stage_manager=\(stage) on_stage=\(onStage) "
            + "ax_target=\(flag(activator.isFrontmost(pid: target))) "
            + "ax_home=\(flag(activator.isFrontmost(pid: home))) "
            + "system_wide=\(pidLabel(activator.frontmost())) "
            + "cg_visible=[\(visible.map { rect($0.bounds) }.joined(separator: ","))] "
            + "ax_frames=[\(frames.map(rect).joined(separator: ","))]"
    }

    /// Frontmost after a run, per-app reads first (Rev 7), then the system-wide read.
    func frontLabel() -> String {
        if activator.isFrontmost(pid: home) == true { return "H" }
        if activator.isFrontmost(pid: target) == true { return "T" }
        return pidLabel(activator.frontmost())
    }

    private func label(_ front: FrontKind) -> String {
        switch front {
        case .home: "H"
        case .target: "T"
        case .other: "O"
        case .unknown: "-"
        }
    }

    private func pidLabel(_ pid: Int32?) -> String {
        guard let pid else { return "-" }
        return pid == home ? "H" : pid == target ? "T" : "O"
    }

    private func flag(_ value: Bool?) -> String { value.map { $0 ? "1" : "0" } ?? "-" }
    private func ms(_ us: Int64) -> String { String(format: "%.1f", Double(us) / 1000) }
    private func rect(_ r: Rect) -> String { "\(r.x),\(r.y) \(r.w)x\(r.h)" }
}
