import Foundation
import HCCapture
import HCCaptureTestSupport
import Testing

/// Refusals, in contract order. Each asserts the exact reason, no frame and the exact fake call log.
extension HCCaptureTests {
    private static func run(
        _ fake: FakeCaptureBackend, _ request: CaptureRequest = Fixture.request(),
        privacy: CapturePrivacy = .off, own: OwnProcesses = OwnProcesses(pids: [1], bundleIDs: [])
    ) async -> CaptureOutcome {
        await Fixture.service(fake, privacy: privacy, own: own).capture(request)
    }

    // MARK: - 1. Private mode

    @Test func privateModeRefusesAnotherAppBeforeAnyBackendCall() async {
        let fake = Fixture.backend()
        let outcome = await Self.run(
            fake, Fixture.request(bundle: "com.apple.Notes"), privacy: .only(Fixture.bundle))
        #expect(outcome.refusal == .privateMode)
        #expect(outcome.frame == nil)
        #expect(fake.calls == [])
        #expect(outcome.span.stage == .policy)
    }

    @Test func refuseAllRefusesEveryClaim() async {
        for bundle in [Fixture.bundle, "com.apple.Notes"] {
            let fake = Fixture.backend()
            let outcome = await Self.run(fake, Fixture.request(bundle: bundle), privacy: .refuseAll)
            #expect(outcome.refusal == .privateMode)
            #expect(fake.calls == [])
        }
    }

    @Test func privateModeComparesBundleIDsByteForByte() async {
        // Different case, and a decomposed é against a precomposed one.
        let cases = [("dev.hcfixture.fixtureapp", Fixture.bundle), ("app.caf\u{E9}", "app.cafe\u{301}")]
        for (claim, only) in cases {
            let fake = Fixture.backend([Fixture.window(7, bundle: claim)])
            let outcome = await Self.run(fake, Fixture.request(bundle: claim), privacy: .only(only))
            #expect(outcome.refusal == .privateMode, "\(claim)")
            #expect(fake.calls == [])
        }
    }

    @Test func privateModeAdmitsTheAllowedAppsWindow() async {
        let fake = Fixture.backend()
        let outcome = await Self.run(fake, privacy: .only(Fixture.bundle))
        #expect(outcome.frame != nil)
        #expect(fake.calls == [.preflight, .list, .scale(7), .capture(7, 1280, 800)])
    }

    @Test func privateModeWindowOwnedByAnotherBundleIsNotTheClaimedApp() async {
        let fake = Fixture.backend([Fixture.window(7, bundle: "com.apple.Notes")])
        let outcome = await Self.run(fake, privacy: .only(Fixture.bundle))
        #expect(outcome.refusal == .notClaimedApp)
        #expect(fake.calls == [.preflight, .list])
    }

    // MARK: - 2, 3. Own process, unknown target

    @Test func ownPidOrBundleIsRefusedBeforeAnyBackendCall() async {
        let byPid = Fixture.backend()
        let pidOutcome = await Self.run(
            byPid, own: OwnProcesses(pids: [Fixture.pid], bundleIDs: []))
        #expect(pidOutcome.refusal == .ownWindow)
        #expect(byPid.calls == [])
        let byBundle = Fixture.backend()
        let bundleOutcome = await Self.run(byBundle, own: OwnProcesses(pids: [], bundleIDs: [Fixture.bundle]))
        #expect(bundleOutcome.refusal == .ownWindow)
        #expect(byBundle.calls == [])
    }

    @Test func defaultOwnProcessesHoldsThisPid() async {
        #expect(OwnProcesses.current.pids.contains(getpid()))
        let fake = Fixture.backend()
        let outcome = await Fixture.service(fake, own: .current).capture(Fixture.request(pid: getpid()))
        #expect(outcome.refusal == .ownWindow)
        #expect(fake.calls == [])
    }

    @Test func unknownTargetIsRefusedBeforeAnyBackendCall() async {
        for request in [
            Fixture.request(pid: nil), Fixture.request(bundle: ""), Fixture.request(bundle: "a b"),
            Fixture.request(bundle: "x\n"), Fixture.request(bundle: String(repeating: "a", count: 256)),
            Fixture.request(pid: 0), Fixture.request(pid: -1),
        ] {
            let fake = Fixture.backend()
            let outcome = await Self.run(fake, request)
            #expect(outcome.refusal == .unknownTarget, "\(request.claim)")
            #expect(fake.calls == [])
        }
    }

    // MARK: - 4. Permission

    @Test func noPermissionNeverListsOrCaptures() async {
        let fake = Fixture.backend()
        fake.granted = false
        let outcome = await Self.run(fake)
        #expect(outcome.refusal == .noPermission)
        #expect(fake.calls == [.preflight])
        #expect(outcome.span.stage == .preflight)
    }

    @Test func permissionDeniedFromTheBackendIsNoPermission() async {
        let listing = Fixture.backend()
        listing.listError = .permissionDenied
        #expect(await Self.run(listing).refusal == .noPermission)
        #expect(listing.calls == [.preflight, .list])
        let capturing = Fixture.backend()
        capturing.captureError = .permissionDenied
        #expect(await Self.run(capturing).refusal == .noPermission)
        let scaling = Fixture.backend()
        scaling.scaleError = .permissionDenied
        #expect(await Self.run(scaling).refusal == .noPermission)
    }

    // MARK: - 5. Selection and claim

    @Test func windowIDOfAnotherAppIsNotTheClaimedApp() async {
        let fake = Fixture.backend([
            Fixture.window(7), Fixture.window(9, pid: 555, bundle: "com.apple.Notes"),
        ])
        let outcome = await Self.run(fake, Fixture.request(windowID: 9))
        #expect(outcome.refusal == .notClaimedApp)
        #expect(fake.calls == [.preflight, .list])
    }

    @Test func windowIDWithSamePidButOtherBundleIsNotTheClaimedApp() async {
        let fake = Fixture.backend([Fixture.window(7, bundle: "com.example.Reused")])
        #expect(await Self.run(fake, Fixture.request(windowID: 7)).refusal == .notClaimedApp)
        let noBundle = Fixture.backend([Fixture.window(7, bundle: nil)])
        #expect(await Self.run(noBundle, Fixture.request(windowID: 7)).refusal == .notClaimedApp)
    }

    /// Rev 2 item 3: a window id owned by one of our pids is `not_claimed_app` (step 5 before step 6).
    @Test func windowIDOwnedByUsIsNotTheClaimedAppExactly() async {
        let fake = Fixture.backend([Fixture.window(7), Fixture.window(8, pid: 77, bundle: "dev.handcuffs")])
        let outcome = await Self.run(
            fake, Fixture.request(windowID: 8), own: OwnProcesses(pids: [77], bundleIDs: ["dev.handcuffs"]))
        #expect(outcome.refusal == .notClaimedApp)
    }

    @Test func claimedPidWindowWithOurBundleIsOwnWindow() async {
        let fake = Fixture.backend()
        let outcome = await Self.run(
            fake, Fixture.request(windowID: 7), own: OwnProcesses(pids: [], bundleIDs: ["dev.other"]))
        #expect(outcome.frame != nil)
        // Step 6 fires on the selected window's bundle; the claim check (step 3) uses the same id, so it
        // can only be reached through the selection path. Exercised directly on the pure policy.
        let picked = CapturePolicy.select(
            Fixture.request(), windows: [Fixture.window(7)], privacy: .off,
            own: OwnProcesses(pids: [], bundleIDs: [Fixture.bundle]))
        #expect(picked == .failure(.ownWindow))
    }

    @Test func unknownWindowIDIsNotFound() async {
        let fake = Fixture.backend()
        #expect(await Self.run(fake, Fixture.request(windowID: 99)).refusal == .notFound)
        #expect(fake.calls == [.preflight, .list])
    }

    @Test func noWindowForTheClaimedPidIsNotFound() async {
        let fake = Fixture.backend([Fixture.window(9, pid: 555, bundle: "com.apple.Notes")])
        #expect(await Self.run(fake).refusal == .notFound)
    }

    @Test func twoWindowsWithoutAHintAreAmbiguous() async {
        let second = Fixture.window(8, frame: CaptureRect(x: 0, y: 0, w: 400, h: 300))
        let fake = Fixture.backend([Fixture.window(7), second])
        #expect(await Self.run(fake).refusal == .ambiguousWindow)
        #expect(fake.calls == [.preflight, .list])
    }

    @Test func windowFrameHintPicksTheWindowTheWalkSaw() async {
        let small = CaptureRect(x: 0, y: 0, w: 400, h: 300)
        let fake = Fixture.backend([Fixture.window(7), Fixture.window(8, frame: small)])
        let outcome = await Self.run(
            fake, Fixture.request(windowFrame: CaptureRect(x: 0.2, y: -0.3, w: 400, h: 300)))
        #expect(outcome.frame?.windowID == 8)
        #expect(fake.calls == [.preflight, .list, .scale(8), .capture(8, 800, 600)])
    }

    @Test func windowFrameHintMatchingNoneOrTwoIsRefused() async {
        let fake = Fixture.backend([Fixture.window(7), Fixture.window(8)])
        let none = await Self.run(fake, Fixture.request(windowFrame: CaptureRect(x: 1, y: 2, w: 3, h: 4)))
        #expect(none.refusal == .notFound)
        let both = await Self.run(fake, Fixture.request(windowFrame: Fixture.window(7).frame))
        #expect(both.refusal == .ambiguousWindow)
    }

    // MARK: - 7, 8. Visibility, size

    @Test func offScreenOrNonZeroLayerIsRefusedWithoutCapture() async {
        for window in [Fixture.window(7, onScreen: false), Fixture.window(7, layer: 3)] {
            let fake = Fixture.backend([window])
            let outcome = await Self.run(fake, Fixture.request(windowID: 7))
            #expect(outcome.refusal == .offScreen)
            #expect(fake.calls == [.preflight, .list])
        }
    }

    @Test func emptyOrNonFiniteWindowIsRefused() async {
        for frame in [CaptureRect(x: 0, y: 0, w: 0, h: 100), CaptureRect(x: 0, y: 0, w: .nan, h: 100)] {
            let fake = Fixture.backend([Fixture.window(7, frame: frame)])
            let outcome = await Self.run(fake, Fixture.request(windowID: 7))
            #expect(outcome.refusal == .emptyWindow)
            #expect(!fake.calls.contains { if case .capture = $0 { true } else { false } })
        }
    }

    // MARK: - 10. Backend failure, and the claim is carried

    @Test func backendFailuresAreCaptureFailedWithASpan() async {
        for error in [CaptureBackendError.windowGone, .failed(code: -3801)] {
            let fake = Fixture.backend()
            fake.captureError = error
            let outcome = await Self.run(fake)
            #expect(outcome.refusal == .captureFailed)
            #expect(outcome.span.stage == .capture)
            let listing = Fixture.backend()
            listing.listError = error
            #expect(await Self.run(listing).refusal == .captureFailed)
        }
    }

    @Test func capturedFrameEchoesAgentClaimAndWindow() async throws {
        let fake = Fixture.backend()
        let frame = try #require(await Self.run(fake).frame)
        #expect(frame.agent == Fixture.agent)
        #expect(frame.claimBundleID == Fixture.bundle)
        #expect(frame.windowID == 7)
        #expect(frame.ownerPID == Fixture.pid)
        #expect(frame.span.agent == Fixture.agent)
    }

    @Test func refusalReasonsAreStableSnakeCase() {
        let all: [CaptureRefusal: String] = [
            .privateMode: "private_mode", .ownWindow: "own_window", .unknownTarget: "unknown_target",
            .noPermission: "no_permission", .notFound: "not_found", .notClaimedApp: "not_claimed_app",
            .ambiguousWindow: "ambiguous_window", .offScreen: "off_screen", .emptyWindow: "empty_window",
            .timedOut: "timed_out", .captureFailed: "capture_failed", .tooLarge: "too_large",
        ]
        #expect(all.count == CaptureRefusal.allCases.count)
        for (reason, raw) in all { #expect(reason.rawValue == raw) }
    }
}
