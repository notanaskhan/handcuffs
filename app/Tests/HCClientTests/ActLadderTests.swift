import Foundation
import HCAccess
import HCClient
import HCInput
import HCProtocol
import HCStop
import Testing

/// F049 test step 3 (evaluator MEDIUM 1): for each op, every failure is stacked at once and the answer is
/// `stopped`; then the failures are cleared one rung at a time, in table order, and each answer is the next
/// rung's reason. A latch check moved below any later rung (mutant M1) turns the first rung red.
@Suite(.serialized) struct ActLadderTests {
    typealias Breaker = @Sendable (ActRig) -> Void

    struct Rung: Sendable {
        let reason: ActReason
        let name: String
        let breakIt: Breaker
    }

    enum Op: String, CaseIterable {
        case keys, insert, launch
    }

    static let target = "fp_000000000000000c"
    static let actID = "act_ladder00001"

    static func rung(_ reason: ActReason, _ name: String, _ breakIt: @escaping Breaker) -> Rung {
        Rung(reason: reason, name: name, breakIt: breakIt)
    }

    /// Rows 1–9: every op.
    static let common: [Rung] = [
        rung(.stopped, "latch") { $0.latch.trigger(reason: .manual) },
        rung(.notArmed, "not live") { _ = $0.arming.end() },
        rung(.badTicket, "mac") { $0.fake.ticketOK = false },
        rung(.badTicket, "live false") { $0.liveFlag = false },
        rung(.badTicket, "arm id") { $0.armIDOverride = "msg_anotherarm0001" },
        rung(.expired, "expired") { $0.expiresIn = -1 },
        rung(.replayed, "replayed") { rig in
            _ = rig.replay.record(actID, expiresNs: Int64.max, now: 0)
        },
        rung(.busy, "bring-forward") { $0.fake.bringForwardBusy = true },
        rung(.privateMode, "private") { $0.fake.privacy = .invalid },
        rung(.wrongApp, "own app") { rig in
            rig.fake.ownPIDs = [ActRig.pid]
            rig.fake.ownBundles = ["com.apple.Notes"]
        },
    ]

    /// Rows 11–17: the app-reading rows (not launch).
    static func local(_ op: Op) -> [Rung] {
        var rungs: [Rung] = [
            rung(.focusChanged, "frontmost") { $0.fake.frontmost = 7 },
            rung(.unreachable, "pre-act reach") { $0.fake.preActOK = false },
            rung(.stale, "gen from the future") { $0.genOverride = 99 },
        ]
        if op == .insert {
            rungs.append(rung(.stale, "target gone") { $0.fake.rows?.removeLast() })
        }
        rungs.append(rung(.secureField, "secure input") { $0.fake.secureInput = true })
        rungs.append(rung(.wrongApp, "focus owner") { $0.fake.focus = .element(node(3), owner: 99) })
        if op == .keys {
            rungs.append(rung(.wrongApp, "system combo") { $0.comboOverride = "cmd+tab" })
        }
        return rungs
    }

    static func rungs(_ op: Op) -> [Rung] { op == .launch ? common : common + local(op) }

    func act(_ rig: ActRig, _ op: Op) throws -> HCMessage {
        let args: ActArgs =
            switch op {
            case .keys: .keys(combo: rig.comboOverride ?? "cmd+t")
            case .insert: .insert(text: "x", at: .selection)
            case .launch: .launch(bundleId: "com.apple.Notes")
            }
        var message = try rig.act(
            args, id: Self.actID, target: op == .insert ? Self.target : nil, expiresIn: rig.expiresIn)
        var body = rig.body(message)
        body.live = rig.liveFlag
        if let arm = rig.armIDOverride { body.armId = arm }
        if let gen = rig.genOverride { body.gen = gen }
        if op == .launch { body.app.pid = nil }
        message.body = .act(body)
        return message
    }

    @Test(arguments: Op.allCases)
    func everyFailureStackedThenClearedInOrder(_ op: Op) throws {
        let rungs = Self.rungs(op)
        for index in rungs.indices {
            let rig = ActRig()
            for rung in rungs[index...] { rung.breakIt(rig) }
            let outcome = rig.answer(try act(rig, op))
            #expect(outcome.status == .refused, "\(op) rung \(rungs[index].name)")
            #expect(outcome.reason == rungs[index].reason, "\(op) rung \(rungs[index].name)")
            #expect(rig.sink.attempts == 0 && rig.fake.writes.isEmpty && rig.fake.opens.isEmpty)
        }
        // Everything cleared: the act runs (or reaches its op-specific end).
        let clean = ActRig()
        let outcome = clean.answer(try act(clean, op))
        #expect(outcome.status != .refused, "\(op) with nothing broken: \(outcome)")
    }
}
