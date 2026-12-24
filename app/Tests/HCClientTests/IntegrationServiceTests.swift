import Foundation
import HCCapture
import HCProtocol
import Testing

@testable import HCClient

/// integrations (ADR 0085): the `integration` member through `CuService` (CuChecks first; the app is
/// `integration.<capability>` with no pid; `integration` args only on that member), over a fake store.
struct IntegrationServiceTests {
    func message(
        _ rig: CuRig, member: String = "integration", bundle: String = "integration.calendar",
        pid: Any = NSNull(), integration: Any? = nil
    ) throws -> HCMessage {
        let list: [String: Any] = [
            "capability": "calendar", "op": "list", "purpose": NSNull(), "span": "today", "start": NSNull(),
            "end": NSNull(), "id": NSNull(), "title": NSNull(), "collection": NSNull(), "location": NSNull(),
            "notes": NSNull(), "due": NSNull(), "name": NSNull(), "judged": NSNull(),
        ]
        return try rig.message(
            member, args: ["integration": integration ?? list], appPid: pid, bundle: bundle)
    }

    func answer(_ rig: CuRig, _ store: FakeStore?, _ message: HCMessage) async throws -> InputResultBody {
        let got = Box<[HCMessage]>([])
        let service = CuService(
            checks: rig.checks, input: CuInput(checks: rig.checks, ledger: rig.ledger), capture: NoCapture(),
            integrations: store.map { IntegrationTools(store: $0) },
            send: { m in got.update { $0.append(m) } })
        service.handle(message)
        for _ in 0..<200 where got.get.isEmpty {
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        guard case .inputResult(let body)? = got.get.first?.body else { throw CancellationError() }
        return body
    }

    @Test func aListRunsAndComesBackOnTheIntegrationField() async throws {
        let rig = CuRig()
        let store = FakeStore()
        store.items = [
            StoreEvent(id: "E1@1", title: "Stand-up", start: Date(), end: Date().addingTimeInterval(900))
        ]
        let body = try await answer(rig, store, message(rig))
        #expect(body.status == .done && body.files == nil && body.integration?.events?.count == 1)
    }

    @Test func onlyTheCapabilityAppWithNoPidAndOnlyTheIntegrationMemberCarryItsArgs() async throws {
        let rig = CuRig()
        let store = FakeStore()
        #expect(
            try await answer(rig, store, message(rig, bundle: "integration.contacts")).reason == .wrongApp)
        #expect(try await answer(rig, store, message(rig, bundle: "com.apple.iCal")).reason == .wrongApp)
        #expect(try await answer(rig, store, message(rig, pid: Int(CuRig.pid))).reason == .wrongApp)
        let click = try await answer(
            rig, store, message(rig, member: "left_click", bundle: "com.apple.Safari", pid: Int(CuRig.pid)))
        #expect(click.reason == .unsupported)
        #expect(try await answer(rig, nil, message(rig)).reason == .unsupported)
    }

    @Test func aStoppedLatchRefusesBeforeTheStoreIsTouched() async throws {
        let rig = CuRig()
        let store = FakeStore()
        store.accessState = .undetermined
        _ = rig.latch.trigger(reason: .doubleEsc)
        let body = try await answer(rig, store, message(rig))
        #expect(body.status == .refused && body.reason == .stopped && store.asked == 0 && store.asks.isEmpty)
    }

    @Test func aDeniedStoreIsNoAccess() async throws {
        let rig = CuRig()
        let store = FakeStore()
        store.accessState = .denied
        let body = try await answer(rig, store, message(rig))
        #expect(body.status == .refused && body.reason == .noAccess)
    }

    /// Security pass: a create held behind the first permission prompt for more than 55 s is `expired`
    /// (the brain stopped waiting at 60 s; a late create would duplicate the event on a retry).
    @Test func aChangeHeldBehindTheFirstPromptPastTheWindowExpires() async throws {
        let rig = CuRig()
        let store = FakeStore()
        store.accessState = .undetermined
        store.onAsk = { rig.now += CuChecks.integrationWindowNs + 1_000_000_000 }
        let create: [String: Any] = [
            "capability": "calendar", "op": "create", "purpose": NSNull(), "span": NSNull(),
            "start": "2026-12-26T09:00", "end": "2026-12-26T10:00", "id": NSNull(), "title": "Focus",
            "collection": NSNull(), "location": NSNull(), "notes": NSNull(), "due": NSNull(),
            "name": NSNull(),
            "judged": NSNull(),
        ]
        let body = try await answer(rig, store, message(rig, integration: create))
        #expect(body.status == .refused && body.reason == .expired && store.items.isEmpty)
    }
}
