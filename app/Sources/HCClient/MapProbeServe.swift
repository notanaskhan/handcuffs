import Dispatch
import Foundation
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
                    beyond: json["beyond"] as? Bool ?? false, menus: json["menus"] as? Bool ?? false)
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
            guard op == "act", let version = json["version"] as? Int, let id = json["id"] as? Int,
                let kind = json["kind"] as? String, let expect = json["expect"] as? String,
                let snap = map.store.current(pid), let el = map.store.element(pid, version: version, id: id),
                let passed = passed(
                    pid: pid, snap: snap, el: el,
                    step: Step(label: "", kind: kind, expect: expect, text: json["text"] as? String),
                    version: version)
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
