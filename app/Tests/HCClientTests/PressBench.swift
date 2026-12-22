import Foundation
import HCAccess
import HCAccessTestSupport
import HCClient
import HCProtocol
import HCStop
import Testing

/// F057: an act rig whose walk (`ActWalk.rows`) and press seam (`ActPressIO`) run over the same FakeAXBackend
/// (a `PressScene`), on the rig's fake clock. `callNs` is what one IPC call costs on that clock (§ 4.2 T11).
final class PressBench: @unchecked Sendable {
    final class Shared: @unchecked Sendable {
        let backend: FakeAXBackend
        init(_ backend: FakeAXBackend) { self.backend = backend }
    }

    let scene: PressScene
    let rig = ActRig()
    let shared: Shared
    /// Runs before each snapshot: 0 is S0 (before the press), 1–3 are S1–S3.
    var beforeSnapshot: (Int) -> Void = { _ in }
    private(set) var snapshots = 0
    /// The fake clock when the press call was made (nil until then).
    private(set) var pressedAt: Int64?

    init(_ scene: PressScene = PressScene(), callNs: Int64 = 0) {
        self.scene = scene
        shared = Shared(scene.backend)
        let shared = shared
        let fake = rig.fake
        let latch = rig.latch
        fake.walkOverride = { pid in
            ActWalk.rows(pid: pid, backend: shared.backend, isCancelled: { latch.isStopped })
        }
        scene.backend.onCall = { call in
            if !call.isSetTimeout { fake.lock.withLock { fake.now += callNs } }
        }
        var io = ActPressIO(
            backend: { shared.backend }, nowNs: { fake.lock.withLock { fake.now } },
            selector: { shared.backend })
        let take = io.snapshot
        io.snapshot = { [unowned self] target, pid, actions, cancel in
            beforeSnapshot(snapshots)
            snapshots += 1
            return take(target, pid, actions, cancel)
        }
        let press = io.press
        io.press = { [unowned self] node, action in
            pressedAt = fake.lock.withLock { fake.now }
            return press(node, action)
        }
        fake.press = io
    }

    var backend: FakeAXBackend { scene.backend }

    /// The fingerprint the act walk gives element `index`.
    func fingerprint(_ index: Int) throws -> String {
        let rows = try #require(ActWalk.rows(pid: ActRig.pid, backend: backend, isCancelled: { false }))
        let node = backend.node(index)
        return try #require(rows.first { $0.node == node }).fingerprint
    }

    func act(_ index: Int? = nil, id: String = "act_press00001") throws -> HCMessage {
        try rig.act(.press, id: id, target: try fingerprint(index ?? scene.target), focusFp: nil)
    }

    func press(_ index: Int? = nil) throws -> ActExecutor.Outcome {
        rig.answer(try act(index))
    }

    /// No key, mouse, AX write or launch effect anywhere (every press test).
    func noOtherEffects() {
        #expect(rig.sink.attempts == 0)
        #expect(rig.fake.writes.isEmpty && rig.fake.opens.isEmpty)
    }

    /// Clears every injected fault.
    func clearFaults() {
        for index in backend.elements.indices { backend.update(index) { $0.faults = [:] } }
        backend.windowsFault = nil
        backend.focusFault = nil
        backend.appFocusedFault = nil
        backend.linkFaults = [:]
    }

    /// Calls made after the press.
    var afterPress: [FakeAXBackend.Call] {
        guard let at = backend.calls.firstIndex(where: { if case .press = $0 { true } else { false } }) else {
            return []
        }
        return Array(backend.calls[(at + 1)...])
    }
}

extension ActExecutor.Outcome {
    var label: String { "\(status)/\(reason.map { "\($0)" } ?? "-")" }
}
