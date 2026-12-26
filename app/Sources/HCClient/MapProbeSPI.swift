import Dispatch
import Foundation
import HCAccess
import HCCapture
import HCInput
import HCProtocol
import HCReach
import HCStop

/// Live map smoke (tools/engine_smoke.sh): the real map, actor and verifier on one app, with the client's own
/// wiring (CuWiring.live) and real input, outside a brain session. Only for self-made test targets; never
/// bundled, never run by tests. A small SPI (`@_spi(MapProbe)`), so the executable builds in release too. Prints JSON lines with closed values and timings (no labels of other apps).
@_spi(MapProbe) public enum MapProbe {
    public struct Step: Sendable {
        public var label: String
        public var kind: String
        public var expect: String
        public var text: String?

        public init(label: String, kind: String, expect: String, text: String?) {
            self.label = label
            self.kind = kind
            self.expect = expect
            self.text = text
        }
    }

    static func now() -> Int { Int(DispatchTime.now().uptimeNanoseconds / 1_000_000) }

    static func line(_ fields: [String: Any]) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: fields, options: [.sortedKeys]) else {
            return "{}"
        }
        return String(decoding: data, as: UTF8.self)
    }

    /// The caller (the hc-map-check executable, its own process) builds the latch, the Live state, the arm tag
    /// and the ledger on the real sink: the client builds those only in ClientApp.
    static func wire(latch: StopLatch, arming: LiveArming, armTag: ArmTag, ledger: HeldLedger) -> MapService?
    {
        let workspace = RealWorkspace()
        let own = OwnApps.current()
        let screen = CuWiring.screenOwner(
            arming: arming, frontBundle: { nil }, own: own, workspace: SendableWorkspace(workspace),
            send: { _ in })
        let cu = CuWiring.live(
            CuWiring.Parts(
                latch: latch, arming: arming, armTag: armTag, ledger: ledger, workspace: workspace,
                privacy: PrivacyMirror(PrivateLatch()), own: own, fence: TaskFence(), send: { _ in },
                screen: screen))
        return cu.map
    }

    public static func run(
        latch: StopLatch, arming: LiveArming, armTag: ArmTag, ledger: HeldLedger, pid: Int32, boxes: Bool,
        menus: Bool = false, lists: Bool = false, steps: [Step], print out: (String) -> Void
    ) {
        guard let map = wire(latch: latch, arming: arming, armTag: armTag, ledger: ledger) else {
            return out(line(["error": "no map"]))
        }
        for pass in ["cold", "warm"] {
            let t0 = now()
            let snap = map.store.queue(pid).sync {
                map.store.build(pid: pid, text: nil, boxes: boxes, lists: lists, menus: menus)
            }
            let els = snap?.elements ?? []
            out(
                line([
                    "map": pass, "ms": now() - t0, "build_ms": snap?.ms ?? -1,
                    "elements": els.count, "native": snap?.native ?? false,
                    "menu_items": els.filter(\.menu).count, "keyed": els.filter { $0.keys != nil }.count,
                    "rows": els.filter { $0.role == "AXRow" }.count, "truncated": snap?.truncated ?? false,
                    "groups": snap?.groups.count ?? 0, "texts": snap?.texts.count ?? 0,
                    "readiness": snap.map { "\($0.readiness)" } ?? "none", "version": snap?.version ?? -1,
                ]))
        }
        let t1 = now()
        let refreshed = map.store.queue(pid).sync { map.store.refresh(pid) }
        out(line(["refresh_ms": now() - t1, "changed": refreshed]))
        for step in steps {
            let t2 = now()
            guard let snap = map.store.current(pid),
                let el = find(step.label, in: snap)
            else {
                out(line(["step": step.kind, "error": "not in map"]))
                continue
            }
            let findMs = now() - t2
            guard let passed = passed(pid: pid, snap: snap, el: el, step: step) else {
                out(line(["step": step.kind, "error": "bad step"]))
                continue
            }
            let t3 = now()
            let done = map.store.queue(pid).sync { map.actor.run(passed, passed.body.args.map!) }
            let o = done.outcome
            var fields: [String: Any] = [
                "step": step.kind, "expect": step.expect, "status": done.status.rawValue,
                "reason": done.reason?.rawValue ?? "", "lookup_ms": findMs, "total_ms": now() - t3,
            ]
            if let o {
                fields["outcome"] = o.outcome.rawValue
                fields["effect"] = o.effectSeen.rawValue
                fields["route"] = o.routeUsed.rawValue
                fields["find_ms"] = o.timings.findMs
                fields["check_ms"] = o.timings.checkMs
                fields["act_ms"] = o.timings.actMs
                fields["verify_ms"] = o.timings.verifyMs
            }
            out(line(fields))
            _ = map.store.queue(pid).sync {
                map.store.build(pid: pid, text: nil, boxes: boxes, lists: lists, menus: menus)
            }
        }
    }

    /// "Label", or "AXRole|Label" when several elements share the label.
    static func find(_ name: String, in snap: MapSnapshot) -> MapElement? {
        let parts = name.split(separator: "|", maxSplits: 1).map(String.init)
        let (role, label) = parts.count == 2 ? (Optional(parts[0]), parts[1]) : (nil, name)
        return snap.elements.first {
            $0.label?.caseInsensitiveCompare(label) == .orderedSame && (role == nil || $0.role == role)
        }
    }

    /// A checked step as `CuChecks` would pass it (the probe is its own gate: self-made targets only).
    static func passed(
        pid: Int32, snap: MapSnapshot, el: MapElement, step: Step, version: Int? = nil,
        drop: MapElement? = nil
    ) -> CuChecks.Passed? {
        func judged(_ el: MapElement) -> [String: Any] {
            [
                "role": el.role, "label": el.label.map { $0 as Any } ?? NSNull(), "sensitive": el.isSensitive,
                "near": el.near.map { $0 as Any } ?? NSNull(), "inferred": el.labelIsInferred,
            ]
        }
        let dropped: Any =
            drop.map { ["element_id": $0.id, "judged": judged($0)] as [String: Any] } ?? NSNull()
        let map: [String: Any] = [
            "drop": dropped,
            "map_version": version ?? snap.version, "element_id": el.id, "kind": step.kind,
            "expected": step.expect,
            "judged": [
                "role": el.role, "label": el.label.map { $0 as Any } ?? NSNull(), "sensitive": el.isSensitive,
                "near": el.near.map { $0 as Any } ?? NSNull(), "inferred": el.labelIsInferred,
            ],
        ]
        let args: [String: Any] = [
            "point": NSNull(), "to": NSNull(), "text": step.text.map { $0 as Any } ?? NSNull(),
            "direction": NSNull(),
            "amount": NSNull(), "repeat": NSNull(), "duration_ms": NSNull(), "mods": NSNull(),
            "files": NSNull(),
            "integration": NSNull(), "map": map,
        ]
        let body: [String: Any] = [
            "action_id": "act_probe\(Int.random(in: 0...99999))", "decision_id": "dec_probe",
            "ticket": String(repeating: "a", count: 64), "arm_id": "msg_mapprobe0001",
            // the probe's own ticket; a slow page may read for a while
            "expires_ns": Int64(clamping: DispatchTime.now().uptimeNanoseconds) + 10_000_000_000,
            "task_seq": 1,
            "shot_id": "shot_00000000", "member": "map_act", "args": args,
            "app": ["bundle_id": "probe.target", "pid": Int(pid)], "fingerprint": NSNull(),
        ]
        let line: [String: Any] = [
            "v": 1, "id": "msg_mapprobe0002", "type": "input", "agent": "agt_probe", "ts_ns": 1, "body": body,
        ]
        guard let data = try? JSONSerialization.data(withJSONObject: line),
            let message = try? HCMessage.decode(line: data), case .input(let input) = message.body
        else { return nil }
        let none = ShotFrame(displayID: 0, frame: CaptureRect(x: 0, y: 0, w: 0, h: 0), width: 0, height: 0)
        return CuChecks.Passed(body: input, agent: "agt_probe", pid: pid, shot: none, point: nil, to: nil)
    }
}
