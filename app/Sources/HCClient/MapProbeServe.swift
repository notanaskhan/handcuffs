import Dispatch
import Foundation
import HCAccess
import HCInput
import HCProtocol
import HCStop

/// Reflex smoke (tools/engine_reflex_smoke.py): the probe as a tiny line server (the executable passes its line reader and printer), so the
/// brain's own Lists and Resolver run against the real map and their pick is pressed by the real actor and
/// verifier. Only for self-made test targets; never bundled, never run by tests. Requests:
///   {"op": "map", "lists": true, "text": null}            -> one `map_result` message line
///   {"op": "act", "version": 7, "id": 3, "kind": "click", "expect": "page"}  -> {"outcome": ..., timings}
///   {"op": "scroll", "x": 600, "y": 500, "lines": -30}   -> {"scrolled": ...} (wheel lines, + is up)
@_spi(MapProbe) extension MapProbe {
    public static func serve(
        latch: StopLatch, arming: LiveArming, armTag: ArmTag, ledger: HeldLedger, pid: Int32, boxes: Bool,
        read: () -> String?, print out: (String) -> Void
    ) {
        guard let map = wire(latch: latch, arming: arming, armTag: armTag, ledger: ledger) else {
            return out(line(["error": "no map"]))
        }
        let app = CuApp(pid: pid, bundleID: "probe.target", name: "probe")
        while let request = read() {
            guard let data = request.data(using: .utf8),
                let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                let op = json["op"] as? String
            else {
                out(line(["error": "bad request"]))
                continue
            }
            if op == "map" {
                let t0 = now()
                let body = MapBody(
                    text: json["text"] as? String, boxes: boxes, lists: json["lists"] as? Bool ?? true,
                    beyond: json["beyond"] as? Bool ?? false, menus: json["menus"] as? Bool ?? false,
                    plain: json["plain"] as? Bool ?? false, also: json["also"] as? String)
                let result = map.store.queue(pid).sync {
                    map.map("msg_mapprobe0003", body, app: app, agent: "agt_probe")
                }
                let message = HCMessage(
                    id: "msg_mapprobe0004", agent: "agt_probe", tsNs: 1, body: .mapResult(result))
                guard let encoded = try? message.encodeCanonical() else {
                    out(line(["error": "encode"]))
                    continue
                }
                out(String(decoding: encoded, as: UTF8.self))
                out(line(["map_ms": now() - t0]))
                continue
            }
            if op == "scroll", let x = json["x"] as? Double, let y = json["y"] as? Double,
                let lines = json["lines"] as? Int
            {  // a wheel scroll at a point of the self-made target (positive: up)
                let posted = ledger.motion(
                    .scroll(dx: 0, dy: Int32(clamping: lines)), at: InputPoint(x: x, y: y), pid: pid)
                out(line(["scrolled": "\(posted)"]))
                continue
            }
            if op == "hit", let x = json["x"] as? Double, let y = json["y"] as? Double {
                out(hit(map, pid: pid, x: x, y: y))
                continue
            }
            if op == "click_at", let x = json["x"] as? Double, let y = json["y"] as? Double {
                out(clickAt(map, latch: latch, pid: pid, x: x, y: y))
                continue
            }
            guard op == "act", let version = json["version"] as? Int, let id = json["id"] as? Int,
                let kind = json["kind"] as? String, let expect = json["expect"] as? String,
                let snap = map.store.current(pid), let el = map.store.element(pid, version: version, id: id),
                let passed = passed(
                    pid: pid, snap: snap, el: el,
                    step: Step(label: "", kind: kind, expect: expect, text: json["text"] as? String),
                    version: version, drop: (json["drop"] as? Int).flatMap { snap.element($0) })
            else {
                out(line(["error": "not in map"]))
                continue
            }
            let t1 = now()
            let done = map.store.queue(pid).sync { map.actor.run(passed, passed.body.args.map!) }
            var fields: [String: Any] = [
                "status": done.status.rawValue, "reason": done.reason?.rawValue ?? "", "total_ms": now() - t1,
            ]
            if let o = done.outcome {
                fields["outcome"] = o.outcome.rawValue
                fields["effect"] = o.effectSeen.rawValue
                fields["route"] = o.routeUsed.rawValue
                fields["find_ms"] = o.timings.findMs
                fields["check_ms"] = o.timings.checkMs
                fields["act_ms"] = o.timings.actMs
                fields["verify_ms"] = o.timings.verifyMs
            }
            out(line(fields))
        }
    }
}

/// Vision smoke (tools/engine_vision_smoke.py): what the map says is at a global point, and a real click there
/// once the same element still answers (the probe is its own gate: self-made targets only).
@_spi(MapProbe) extension MapProbe {
    static func hit(_ map: MapService, pid: Int32, x: Double, y: Double) -> String {
        map.store.queue(pid).sync { () -> String in
            guard let node = map.actor.hitAt(pid, x, y) else { return line(["role": "", "found": false]) }
            let r = map.actor.ax.read(node)
            let (label, _) = map.actor.verifier.reader.label(node, r)
            let known = map.store.current(pid)?.elements.first { $0.node == node }
            return line([
                "found": true, "role": r.role ?? "", "label": label ?? "", "secure": r.secure,
                "known": known?.id ?? 0, "press": map.actor.ax.actions(node)?.contains("AXPress") ?? false,
            ])
        }
    }

    static func clickAt(_ map: MapService, latch: StopLatch, pid: Int32, x: Double, y: Double) -> String {
        map.store.queue(pid).sync { () -> String in
            let point = InputPoint(x: x, y: y)
            guard let node = map.actor.hitAt(pid, x, y),
                let snap = map.store.current(pid) ?? map.store.build(pid: pid, text: nil, boxes: true)
            else { return line(["status": "refused", "reason": "nothing"]) }
            let el = MapElement(
                id: 1, role: "probe", label: nil, labelIsInferred: false,
                frame: AXRect(x: x - 1, y: y - 1, width: 2, height: 2), enabled: true, focused: false,
                selected: nil, canPress: true, isSensitive: false, window: 0, node: node)
            guard
                let passed = passed(
                    pid: pid, snap: snap, el: el,
                    step: Step(label: "", kind: "click", expect: "any", text: nil))
            else { return line(["status": "refused", "reason": "bad"]) }
            let t0 = now()
            let refusal = map.actor.press(point, passed, pid) { map.actor.hitAt(pid, x, y) == node }
            return line([
                "status": refusal == nil ? "done" : "refused", "reason": refusal?.rawValue ?? "",
                "ms": now() - t0,
            ])
        }
    }
}
