import Foundation
import HCAccess
import HCAccessTestSupport
import HCClient
import HCProtocol
import HCStop
import Testing

/// F050 (docs/sprints/F050.md § 3 C1–C5, § 11.7 C9): the client re-resolves the target by fingerprint in a
/// fresh walk right before acting. The observation comes from `ObserveService` and the act's walk from
/// `ActWalk.rows` (the walk `ActWiring` uses), both over the same FakeAXBackend, so these tests compare the two
/// real walks rather than hand-made fingerprints.
@Suite(.serialized) struct ReverifyTests {
    /// A FakeAXBackend shared with the act walk's `@Sendable` closure (tests drive it from one thread).
    final class Shared: @unchecked Sendable {
        let backend: FakeAXBackend
        init(_ backend: FakeAXBackend) { self.backend = backend }
    }

    /// The Scene (window "Sign up" > group > Save, Name, Password), its observe service and an act rig whose
    /// walk is the production `ActWalk.rows` over the Scene's backend.
    final class Bench {
        let scene = Scene()
        let outbox = Outbox()
        let rig = ActRig()
        let shared: Shared
        let service: ObserveService

        init() {
            shared = Shared(scene.backend)
            service = scene.service(outbox)
            let shared = shared
            let latch = rig.latch
            rig.fake.walkOverride = { pid in
                ActWalk.rows(pid: pid, backend: shared.backend, isCancelled: { latch.isStopped })
            }
        }

        var name: Int { scene.backend.elements.firstIndex { $0.title == "Name" }! }

        func observe() throws -> ObservationBody {
            try #require(observeNow(service, try observeBody()))
        }

        func fingerprint(_ label: String, in body: ObservationBody) throws -> String {
            try #require(body.elements.first { $0.label == label }).fingerprint
        }

        /// The Name field is focused (AX), with "ab" and the caret at its end (FakeWorld's edit seam is keyed
        /// by `FakeWorld.id`, which is -1 for a FakeAXBackend node).
        func focusName() {
            rig.fake.focus = .element(scene.backend.node(name), owner: ActRig.pid)
            rig.fake.values = [-1: "ab"]
            rig.fake.ranges = [-1: (2, 0)]
            rig.fake.settable = [-1]
            rig.fake.rangeSettable = [-1]  // F058: the insert sets the insertion point first
        }

        func insert(_ fingerprint: String) throws -> HCMessage {
            try rig.act(.insert(text: "cd", at: .selection), target: fingerprint, focusFp: fingerprint)
        }

        func moveName(x: Double) {
            scene.backend.update(name) { element in
                if let frame = element.frame {
                    element.frame = AXRect(x: x, y: frame.y, width: frame.width, height: frame.height)
                }
            }
        }

        func noEffects() {
            #expect(rig.sink.attempts == 0)
            #expect(rig.fake.writes.isEmpty && rig.fake.opens.isEmpty)
        }
    }

    /// C1: one tree, two walks, the same fingerprints; and moving the whole window keeps them (window-relative).
    @Test func observeAndActWalksAgree() throws {
        let bench = Bench()
        let observed = Set(try bench.observe().elements.map(\.fingerprint))
        let walked = try #require(
            ActWalk.rows(pid: appPID, backend: bench.scene.backend, isCancelled: { false }))
        #expect(!observed.isEmpty && Set(walked.map(\.fingerprint)) == observed)
        for index in bench.scene.backend.elements.indices {
            bench.scene.backend.update(index) { element in
                if let frame = element.frame {
                    element.frame = AXRect(
                        x: frame.x + 300, y: frame.y + 40, width: frame.width, height: frame.height)
                }
            }
        }
        let moved = try #require(
            ActWalk.rows(pid: appPID, backend: bench.scene.backend, isCancelled: { false }))
        #expect(Set(moved.map(\.fingerprint)) == observed)
    }

    /// C2 (F050-1): the target's label changed between the observation and the act -> stale, nothing written,
    /// and the act really walked the app again (backend calls after the observe).
    @Test func aLabelChangedSinceTheObservationIsStale() throws {
        let bench = Bench()
        let target = try bench.fingerprint("Name", in: try bench.observe())
        bench.focusName()
        bench.scene.backend.update(bench.name) { $0.title = "Full name" }
        let before = bench.scene.backend.calls.count
        #expect(bench.rig.refused(try bench.insert(target)) == .stale)
        #expect(bench.scene.backend.calls.count > before)  // mutant M1: no fresh walk
        bench.noEffects()
    }

    /// C3 (F050-3): a 2-point move inside the 8-point bucket keeps the fingerprint: the act goes through.
    @Test func aTwoPointMoveInsideTheBucketActs() throws {
        let bench = Bench()
        let target = try bench.fingerprint("Name", in: try bench.observe())
        bench.focusName()
        bench.moveName(x: 112)  // window-relative x 10 -> 12: bucket 1 both times
        let outcome = bench.rig.answer(try bench.insert(target))
        #expect(outcome.status == .verified)
        #expect(bench.rig.fake.writes.map(\.1) == ["cd"])
    }

    /// C4 (ADR 0038, G2): re-verify is exact. One point across a bucket edge is stale, never "close enough".
    @Test func aOnePointMoveAcrossABucketEdgeIsStale() throws {
        let bench = Bench()
        bench.moveName(x: 115)  // window-relative 15: bucket 1
        let target = try bench.fingerprint("Name", in: try bench.observe())
        bench.focusName()
        bench.moveName(x: 116)  // window-relative 16: bucket 2 (mutant M3: tolerant match)
        #expect(bench.rig.refused(try bench.insert(target)) == .stale)
        bench.noEffects()
    }

    /// C5: an editable field's value is no part of its fingerprint, so typing doesn't make it stale.
    @Test func aValueChangeOfAnEditableFieldStillActs() throws {
        let bench = Bench()
        let target = try bench.fingerprint("Name", in: try bench.observe())
        bench.focusName()
        bench.scene.backend.update(bench.name) { $0.value = .string("Ada Lovelace") }
        #expect(bench.rig.answer(try bench.insert(target)).status == .verified)
    }

    /// C9: a walk cut by the stop latch yields no rows (never a partial table) and the act is `stopped`; a walk
    /// that fails without a stop is `stale`. Either way nothing is posted or written.
    @Test func aCancelledWalkWritesNothing() throws {
        let bench = Bench()
        let target = try bench.fingerprint("Name", in: try bench.observe())
        bench.focusName()
        var reads = 0
        #expect(
            ActWalk.rows(
                pid: appPID, backend: bench.scene.backend,
                isCancelled: {
                    reads += 1
                    return reads > 3
                }) == nil)  // mutant M23: a cancelled walk returns what it had
        let latch = bench.rig.latch
        bench.scene.backend.onCall = { _ in _ = latch.trigger(reason: .manual) }
        #expect(bench.rig.refused(try bench.insert(target)) == .stopped)
        bench.noEffects()
        let failed = ActRig()
        failed.fake.rows = nil
        #expect(
            failed.refused(try failed.act(.insert(text: "x", at: .selection), target: "fp_000000000000000c"))
                == .stale)
        #expect(failed.sink.attempts == 0 && failed.fake.writes.isEmpty)
    }
}
