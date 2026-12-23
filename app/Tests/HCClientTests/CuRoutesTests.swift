import CoreGraphics
import Foundation
import HCAccess
import HCCapture
import HCInput
import HCInputTestSupport
import HCProtocol
import HCStop
import Testing

@testable import HCClient

/// vision-p2 (ADR 0076, protocol v1.16): the direct routes, the yield to the user, private windows and the
/// focus re-check, on fakes (no screen, no real input).
struct CuRoutesTests {
    // MARK: paste, open_url, spotlight, spaces

    @Test func pasteAlwaysPastesEvenOneCharacter() throws {
        let rig = CuRig()
        // the gate binds the focus it judged
        let judged = rig.element!.fingerprint(owner: "com.apple.Safari")
        #expect(
            (try? rig.run(try rig.message("paste", args: ["text": "é"], fingerprint: judged)).get()) != nil)
        #expect(rig.pasted == ["é"] && rig.ledger.held.isEmpty)
    }

    @Test func pasteIntoASecureFocusIsRefused() throws {
        let rig = CuRig()
        rig.focusSet = true
        rig.focus = CuElement(
            role: "AXSecureTextField", subrole: nil, label: "Password", inWeb: true, frame: nil)
        #expect(rig.run(try rig.message("paste", args: ["text": "hi"])).failureValue == .secureField)
        #expect(rig.pasted.isEmpty && rig.sink.events.isEmpty)
    }

    @Test func openURLOpensWithTheJudgedBrowserOnly() throws {
        let rig = CuRig()
        rig.trusted = true
        let url = "https://www.youtube.com/results?search_query=lo-fi"
        let got = rig.run(
            try rig.message("open_url", args: ["text": url], appPid: NSNull(), bundle: "com.google.Chrome"))
        #expect((try? got.get()) != nil)
        #expect(rig.opened.map(\.absoluteString) == [url])
        for bad in ["file:///etc/passwd", "javascript:alert(1)", "https://user:pw@evil.example/", "https://"]
        {
            let other = CuRig()
            other.trusted = true
            #expect(
                other.run(try other.message("open_url", args: ["text": bad], appPid: NSNull())).failureValue
                    == .unsupported, "\(bad)")
            #expect(other.opened.isEmpty)
        }
        let notBrowser = CuRig()
        notBrowser.trusted = true
        notBrowser.handles = false
        #expect(
            notBrowser.run(try notBrowser.message("open_url", args: ["text": url], appPid: NSNull()))
                .failureValue
                == .unsupported)
        let untrusted = CuRig()
        #expect(
            untrusted.run(try untrusted.message("open_url", args: ["text": url], appPid: NSNull()))
                .failureValue
                == .unsupported)
    }

    @Test func spotlightPostsTheChordThenPastesTheQueryIntoSpotlight() throws {
        let rig = CuRig()
        rig.spotlightPid = 99
        #expect((try? rig.run(try rig.message("spotlight", args: ["text": "Calculator"])).get()) != nil)
        #expect(rig.sink.chords == [.spotlight])
        #expect(rig.pasted == ["Calculator"])
        #expect(rig.sink.events.allSatisfy { $0.pid == 99 })  // ⌘V went to Spotlight, never Return
        #expect(!rig.sink.events.contains { $0.input == .key(36) })
        let none = CuRig()
        #expect(none.run(try none.message("spotlight", args: ["text": "x"])).failureValue == .failed)
        #expect(none.pasted.isEmpty)
    }

    @Test func spacesPostOnlyTheirChord() throws {
        let rig = CuRig()
        #expect((try? rig.run(try rig.message("space_left")).get()) != nil)
        #expect((try? rig.run(try rig.message("space_right")).get()) != nil)
        #expect(rig.sink.chords == [.spaceLeft, .spaceRight] && rig.sink.events.isEmpty)
    }

    @Test func appLevelRoutesNeedNoPidButOthersDo() throws {
        let rig = CuRig()
        #expect((try? rig.run(try rig.message("space_left", appPid: NSNull())).get()) != nil)
        #expect(
            rig.run(try rig.message("left_click", args: ["point": ["x": 5, "y": 5]], appPid: NSNull()))
                .failureValue == .wrongApp)
    }

    // MARK: yield and the typing pause

    @Test func userInputJustNowRefusesBeforeAnyEffect() throws {
        let rig = CuRig()
        rig.userActive = true
        #expect(
            rig.run(try rig.message("left_click", args: ["point": ["x": 5, "y": 5]])).failureValue
                == .userActive)
        #expect(rig.sink.events.isEmpty && rig.sink.chords.isEmpty)
    }

    @Test func userInputMidStepStopsTheNextEffectAndReleases() throws {
        let rig = CuRig()
        let sink = rig.sink
        let count = Box(0)
        var world = rig.world
        world.userActive = { count.get >= 1 }  // the user moves after the first repeat
        sink.afterPost = { event in if !event.down, event.input == .key(37) { count.update { $0 += 1 } } }
        let checks = CuChecks(
            latch: rig.latch, arming: rig.arming, armTag: rig.armTag, replay: ReplayWindow(), fence: nil,
            shots: rig.shots, world: world)
        let message = try rig.message("key", args: ["text": "cmd+l", "repeat": 5])
        guard case .input(let body) = message.body, case .success(let passed) = checks.run(message, body)
        else {
            Issue.record("checks refused")
            return
        }
        #expect(CuInput(checks: checks, ledger: rig.ledger).execute(passed).failureValue == .userActive)
        #expect(sink.events.filter { $0.input == .key(37) && $0.down }.count == 1)
        #expect(rig.ledger.held.isEmpty)
    }

    @Test func aFocusMoveWaitsForTheTypingPauseThenGivesUpBusy() throws {
        let rig = CuRig()
        rig.typingPaused = false
        rig.trusted = true
        #expect(
            rig.run(try rig.message("launch", args: ["text": "com.apple.Safari"], appPid: NSNull()))
                .failureValue
                == .busy)
        #expect(rig.run(try rig.message("space_left")).failureValue == .busy)
        #expect(rig.sink.chords.isEmpty)
        // a click on the app in front needs no pause
        #expect(
            (try? rig.run(try rig.message("left_click", args: ["point": ["x": 5, "y": 5]])).get()) != nil)
    }

    @Test func aClickOnAnotherAppWaitsForTheTypingPause() throws {
        let rig = CuRig()
        rig.typingPaused = false
        rig.front = CuApp(pid: 7, bundleID: "com.other", name: "Other")
        #expect(
            rig.run(try rig.message("left_click", args: ["point": ["x": 5, "y": 5]])).failureValue == .busy)
        #expect(rig.sink.events.isEmpty)
    }

    // MARK: private windows, focus re-check

    @Test func aPrivateWindowInFrontRefusesInputHitAndScreen() async throws {
        let rig = CuRig()
        rig.privatePids = [CuRig.pid]
        #expect(rig.run(try rig.message("type", args: ["text": "hi"])).failureValue == .privateWindow)
        #expect(rig.sink.events.isEmpty)
        let service = CuService(
            checks: rig.checks, input: CuInput(checks: rig.checks, ledger: rig.ledger),
            capture: GrantedCapture(),
            send: { _ in })
        let hit = service.hit("msg_hit000000009", HitTestBody(shotId: CuRig.shotID, point: nil))
        #expect(hit.reason == .privateWindow && hit.facts == nil)
        let screen = await service.screen("msg_scr000000009", ScreenBody(purpose: .turn, region: nil))
        guard case .screenResult(let body) = screen else {
            Issue.record("not a screen result")
            return
        }
        #expect(body.reason == .privateWindow && body.image == nil)
    }

    @Test func typingRechecksTheFocusedElementRightBeforePosting() throws {
        let rig = CuRig()
        let judged = rig.element!.fingerprint(owner: "com.apple.Safari")
        #expect(
            (try? rig.run(try rig.message("type", args: ["text": "x"], fingerprint: judged)).get()) != nil)
        let moved = CuRig()
        moved.focusSet = true
        moved.focus = CuElement(role: "AXTextField", subrole: nil, label: "Other", inWeb: true, frame: nil)
        #expect(
            moved.run(try moved.message("key", args: ["text": "cmd+l"], fingerprint: judged)).failureValue
                == .stale)
        #expect(moved.sink.events.isEmpty)
    }

    @Test func hitFactsCarryTheReturnStructure() throws {
        let rig = CuRig()
        rig.element = CuElement(
            role: "AXComboBox", subrole: nil, label: "Search", inWeb: true, frame: nil,
            ancestry: .init(
                inWeb: true, container: WalkContainer.none, inSearch: true, inToolbar: false,
                defaultButton: false,
                autocomplete: true))
        let service = CuService(
            checks: rig.checks, input: CuInput(checks: rig.checks, ledger: rig.ledger), capture: NoCapture(),
            send: { _ in })
        let facts = service.hit("msg_hit000000010", HitTestBody(shotId: CuRig.shotID, point: nil)).facts
        #expect(
            facts?.container == HitContainer.none && facts?.inSearch == true && facts?.autocomplete == true)
        #expect(facts?.inToolbar == false && facts?.defaultButton == false && facts?.inWeb == true)
        rig.element = CuElement(role: "AXButton", subrole: nil, label: "Go", inWeb: nil, frame: nil)
        let unknown = service.hit("msg_hit000000011", HitTestBody(shotId: CuRig.shotID, point: nil)).facts
        #expect(unknown?.container == nil && unknown?.inSearch == nil && unknown?.defaultButton == nil)
    }
}

/// A capture backend that says Screen Recording is granted and never captures (a private window must refuse
/// before any capture).
struct GrantedCapture: DisplayCaptureBackend {
    func screenRecordingGranted() -> Bool { true }
    func mainDisplay() async throws(CaptureBackendError) -> DisplayFacts? { nil }
    func captureDisplay(
        _ displayID: UInt32, size: PixelSize, source: CaptureRect?, excluded: @Sendable (String) -> Bool
    ) async throws(CaptureBackendError) -> CGImage {
        throw .permissionDenied
    }
}
