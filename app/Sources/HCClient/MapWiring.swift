import Dispatch
import Foundation
import HCAccess
import HCInput

/// Live map on the real backends (RealMapAX). Built only by `CuWiring.live`; compiled, never run by tests.
enum MapWiring {
    static func attach(
        _ cu: CuService, hitTest: RealAXHitTest, presser: RealAXPressBackend,
        webHost: @escaping @Sendable (Int32) -> Bool
    ) {
        let ax = RealMapAX()
        let nowMs: @Sendable () -> Int = { Int(DispatchTime.now().uptimeNanoseconds / 1_000_000) }
        let reader = MapReader(
            ax: ax, sleepMs: { Thread.sleep(forTimeInterval: Double($0) / 1000) }, nowMs: nowMs)
        let store = MapStore(
            reader: reader, nowMs: nowMs, webHost: webHost, privateWindow: cu.world.privateWindow)
        let actor = MapActor(
            input: cu.input, store: store, ax: ax, verifier: MapVerifier(ax: ax, reader: reader),
            // security review: the raw hit-test answer only (no geometry guess: it knows no z-order)
            hitAt: { pid, x, y in hitTest.element(pid: pid, x: x, y: y, timeout: 0.1) }, nowMs: nowMs,
            // v1.29: native controls only (never web content, § 10.5); at most one call per action, never retried
            axPress: { node in presser.press(node, .press) })
        cu.map = MapService(
            store: store, checks: cu.checks, input: cu.input, actor: actor, nowMs: nowMs, send: cu.send)
    }
}
