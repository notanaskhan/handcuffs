import Foundation
import HCInput
import HCInputTestSupport
import HCProtocol
import HCStop
import Testing

@testable import HCClient

/// sys-controls (ADR 0078, protocol v1.17): `media` (the system media and volume keys) and `window` (full screen,
/// minimize, tile, other display, minimize all) on fakes: no screen, no real input, no AX.
final class FakeWindows: @unchecked Sendable {
    var running: [String: Int32] = ["com.google.Chrome": 50, "com.apple.Notes": 51]
    var apps: [CuApp] = [
        CuApp(pid: CuRig.pid, bundleID: "com.apple.Safari", name: "Safari"),
        CuApp(pid: 51, bundleID: "com.apple.Notes", name: "Notes"),
        CuApp(pid: 60, bundleID: "com.1password.1password", name: "1Password"),
        CuApp(pid: 61, bundleID: "dev.handcuffs.app", name: "handcuffs"),
        CuApp(pid: 62, bundleID: "com.apple.systempreferences", name: "System Settings"),
    ]
    var state: CuWindowState? = CuWindowState(
        frame: CuRect(x: 100, y: 100, w: 800, h: 600), fullScreen: false)
    var screens = [
        CuDisplay(frame: CuRect(x: 0, y: 0, w: 1512, h: 982), visible: CuRect(x: 0, y: 25, w: 1512, h: 957)),
        CuDisplay(
            frame: CuRect(x: 1512, y: 0, w: 1920, h: 1080), visible: CuRect(x: 1512, y: 0, w: 1920, h: 1080)),
    ]
    var frames: [(Int32, CuRect)] = []
    var fullScreens: [(Int32, Bool)] = []
    var minimized: [Int32] = []
    var hidden: [Int32] = []
    var onEffect: () -> Void = {}
    /// fix-actions: what each route really does (the window tool now checks the effect)
    var minimizedNow = 0
    var minimizeWorks = true
    var buttonWorks = true
    var pressedButton = 0
    var frameSticks = true
    var fullScreenSticks = true
    /// what each route answers (false: it couldn't act, so the next route may run)
    var minimizeAnswers = true
    var buttonAnswers = true
    var fullScreenAnswers = true

    var world: CuWindows {
        CuWindows(
            runningPid: { [self] in running[$0] }, regularApps: { [self] in apps },
            window: { [self] _ in state }, displays: { [self] in screens },
            setFrame: { [self] pid, rect in
                onEffect()
                frames.append((pid, rect))
                if frameSticks { state?.frame = rect }
                return true
            },
            setFullScreen: { [self] pid, on in
                fullScreens.append((pid, on))
                if fullScreenSticks && fullScreenAnswers { state?.fullScreen = on }
                return fullScreenAnswers
            },
            minimize: { [self] pid in
                minimized.append(pid)
                if minimizeWorks && minimizeAnswers { minimizedNow += 1 }
                return minimizeAnswers  // true even when nothing happened (the launch test's AXMinimized)
            },
            hide: { [self] pid in
                onEffect()
                hidden.append(pid)
                return true
            },
            minimizedCount: { [self] _ in minimizedNow },
            pressMinimize: { [self] _ in
                pressedButton += 1
                if buttonWorks && buttonAnswers { minimizedNow += 1 }
                return buttonAnswers
            })
    }
}

struct CuSystemControlsTests {
    private func rig() -> (CuRig, FakeWindows) {
        let rig = CuRig()
        let windows = FakeWindows()
        rig.windows = windows.world
        return (rig, windows)
    }

    private func window(_ rig: CuRig, _ action: String, bundle: String = "com.google.Chrome") throws
        -> HCMessage
    {
        try rig.message("window", args: ["text": action], appPid: NSNull(), bundle: bundle)
    }

    // MARK: media

    @Test func mediaPostsTheSystemKeyWhileTheJudgedAppIsInFront() throws {
        let (rig, _) = rig()
        for key in MediaKey.allCases {
            #expect((try? rig.run(try rig.message("media", args: ["text": key.rawValue])).get()) != nil)
        }
        #expect(rig.sink.mediaKeys == MediaKey.allCases)
        #expect(rig.sink.events.isEmpty && rig.sink.chords.isEmpty && rig.ledger.held.isEmpty)
    }

    @Test func mediaRefusesWhenTheFrontAppChangedOrNoPidOrAnUnknownKey() throws {
        let (rig, _) = rig()
        rig.front = CuApp(pid: 77, bundleID: "com.apple.Notes", name: "Notes")
        #expect(rig.run(try rig.message("media", args: ["text": "mute"])).failureValue == .stale)
        #expect(
            rig.run(try rig.message("media", args: ["text": "mute"], appPid: NSNull())).failureValue
                == .wrongApp)
        let (other, _) = self.rig()
        #expect(other.run(try other.message("media", args: ["text": "louder"])).failureValue == .unsupported)
        #expect(rig.sink.mediaKeys.isEmpty && other.sink.mediaKeys.isEmpty)
    }

    @Test func mediaNeverPostsAfterAStopOrWhileTheUserIsActive() throws {
        let (rig, _) = rig()
        _ = rig.latch.trigger(reason: .doubleEsc)
        #expect(rig.run(try rig.message("media", args: ["text": "mute"])).failureValue == .stopped)
        let (busy, _) = self.rig()
        busy.userActive = true
        #expect(busy.run(try busy.message("media", args: ["text": "mute"])).failureValue == .userActive)
        #expect(rig.sink.mediaKeys.isEmpty && busy.sink.mediaKeys.isEmpty)
    }

    // MARK: window

    @Test func tilesTheNamedAppIntoTheVisibleHalvesOfItsDisplay() throws {
        let (rig, windows) = rig()
        #expect((try? rig.run(try window(rig, "tile_left")).get()) != nil)
        #expect((try? rig.run(try window(rig, "tile_right", bundle: "com.apple.Notes")).get()) != nil)
        #expect(windows.frames.map(\.0) == [50, 51])
        #expect(
            windows.frames.map(\.1) == [
                CuRect(x: 0, y: 25, w: 756, h: 957), CuRect(x: 756, y: 25, w: 756, h: 957),
            ])
    }

    @Test func fullScreenMinimizeAndOtherDisplay() throws {
        let (rig, windows) = rig()
        for action in ["full_screen", "exit_full_screen", "minimize", "other_display"] {
            #expect((try? rig.run(try window(rig, action)).get()) != nil, "\(action)")
        }
        #expect(windows.fullScreens.map(\.1) == [true, false] && windows.minimized == [50])
        let moved = try #require(windows.frames.first?.1)
        #expect(moved.x >= 1512 && moved.x + moved.w <= 1512 + 1920 && moved.w == 800 && moved.h == 600)
    }

    // fix-actions (launch test 2026-12-26): "minimize Notes" said done while AXMinimized stayed false.
    @Test func minimizeFallsBackOnlyWhenARouteCouldNotAct() throws {
        let (rig, windows) = rig()
        windows.minimizeAnswers = false
        #expect((try? rig.run(try window(rig, "minimize")).get()) != nil)
        #expect(windows.pressedButton == 1 && windows.minimizedNow == 1 && rig.sink.events.isEmpty)

        let (keyed, still) = self.rig()
        still.minimizeAnswers = false
        still.buttonAnswers = false
        keyed.sink.afterPost = { [still] event in
            if case .key = event.input, event.down { still.minimizedNow += 1 }  // the app obeys ⌘M
        }
        #expect((try? keyed.run(try window(keyed, "minimize")).get()) != nil)
        let downs = keyed.sink.events.filter(\.down).map(\.input)
        #expect(downs.first == .modifier(.command) && downs.count == 2 && keyed.ledger.held.isEmpty)
    }

    /// Security review: a route that acted but showed no effect ends it: never a second minimize.
    @Test func aMinimizeThatActedButShowedNothingIsFailedWithNoOtherRoute() throws {
        let (rig, windows) = rig()
        windows.minimizeWorks = false
        #expect(rig.run(try window(rig, "minimize")).failureValue == .failed)
        #expect(windows.minimized == [50] && windows.pressedButton == 0 && rig.sink.events.isEmpty)
    }

    @Test func aTileTheAppDoesNotTakeIsFailedAfterOneWrite() throws {
        let (rig, windows) = rig()
        windows.frameSticks = false
        #expect(rig.run(try window(rig, "tile_left")).failureValue == .failed)
        #expect(windows.frames.count == 1)
        #expect(windows.state?.frame == CuRect(x: 100, y: 100, w: 800, h: 600))
    }

    @Test func aTileWithinTheToleranceIsDone() {
        let want = CuRect(x: 0, y: 25, w: 756, h: 957)
        #expect(CuInput.matches(CuRect(x: 2, y: 25, w: 750, h: 950), want))
        #expect(!CuInput.matches(CuRect(x: 57, y: 25, w: 900, h: 957), want))  // the launch test's overlap
    }

    /// Security review: never a ⌃⌘F after a write that acted (it would toggle full screen back).
    @Test func fullScreenThatDoesNotStickFailsWithoutTheShortcut() throws {
        let (rig, windows) = rig()
        windows.fullScreenSticks = false
        #expect(rig.run(try window(rig, "full_screen")).failureValue == .failed)
        #expect(windows.fullScreens.map(\.1) == [true] && rig.sink.events.isEmpty)
    }

    @Test func aRefusedFullScreenWriteFallsBackToTheShortcut() throws {
        let (rig, windows) = rig()
        windows.fullScreenAnswers = false
        _ = rig.run(try window(rig, "full_screen"))
        #expect(
            rig.sink.events.filter(\.down).map(\.input).prefix(2) == [
                .modifier(.command), .modifier(.control),
            ])
    }

    @Test func aWindowStepOnAnAppThatIsNotRunningIsRefused() throws {
        let (rig, windows) = rig()
        windows.running = [:]
        #expect(rig.run(try window(rig, "minimize")).failureValue == .notRunning)
        #expect(windows.minimized.isEmpty)
    }

    @Test func neverOnHandcuffsPasswordManagersOrSystemSettings() throws {
        for bundle in ["dev.handcuffs.app", "com.1password.1password", "com.apple.systempreferences"] {
            let (rig, windows) = rig()
            windows.running[bundle] = 70
            #expect(
                rig.run(try window(rig, "minimize", bundle: bundle)).failureValue == .wrongApp, "\(bundle)")
            #expect(windows.minimized.isEmpty)
        }
    }

    @Test func tilingAFullScreenWindowOrOneWithNoDisplayFails() throws {
        let (rig, windows) = rig()
        windows.state = CuWindowState(frame: CuRect(x: 0, y: 0, w: 1512, h: 982), fullScreen: true)
        #expect(rig.run(try window(rig, "tile_left")).failureValue == .failed)
        windows.state = nil
        #expect(rig.run(try window(rig, "tile_right")).failureValue == .failed)
        let (one, single) = self.rig()
        single.screens = [single.screens[0]]
        #expect(one.run(try window(one, "other_display")).failureValue == .failed)
        #expect(windows.frames.isEmpty && single.frames.isEmpty)
    }

    @Test func minimizeAllHidesEveryRegularAppButOursAndTheExcludedOnes() throws {
        let (rig, windows) = rig()
        #expect((try? rig.run(try window(rig, "minimize_all", bundle: "com.apple.Safari")).get()) != nil)
        #expect(windows.hidden == [CuRig.pid, 51])
    }

    @Test func minimizeAllNeedsTheJudgedFrontApp() throws {
        let (rig, windows) = rig()
        #expect(rig.run(try window(rig, "minimize_all", bundle: "com.apple.Notes")).failureValue == .stale)
        #expect(windows.hidden.isEmpty)
    }

    @Test func aStopMidMinimizeAllEndsItBeforeTheNextApp() throws {
        let (rig, windows) = rig()
        let latch = rig.latch
        windows.onEffect = { _ = latch.trigger(reason: .doubleEsc) }
        #expect(rig.run(try window(rig, "minimize_all", bundle: "com.apple.Safari")).failureValue == .stopped)
        #expect(windows.hidden == [CuRig.pid])
    }

    @Test func windowMovesWaitForTheTypingPause() throws {
        let (rig, windows) = rig()
        rig.typingPaused = false
        #expect(rig.run(try window(rig, "tile_left")).failureValue == .busy)
        #expect(windows.frames.isEmpty)
    }

    @Test func unknownWindowActionsAreUnsupported() throws {
        let (rig, windows) = rig()
        #expect(rig.run(try window(rig, "maximize")).failureValue == .unsupported)
        #expect(windows.frames.isEmpty && windows.minimized.isEmpty)
    }

    // MARK: layout

    @Test func cocoaScreensBecomeTopLeftDisplays() {
        // main 1512x982 with a 25 pt menu bar and a 70 pt Dock; a second screen above-right of it
        let main = CuDisplay.fromCocoa(
            frame: CuRect(x: 0, y: 0, w: 1512, h: 982), visible: CuRect(x: 0, y: 70, w: 1512, h: 887),
            mainHeight: 982)
        #expect(
            main
                == CuDisplay(
                    frame: CuRect(x: 0, y: 0, w: 1512, h: 982), visible: CuRect(x: 0, y: 25, w: 1512, h: 887))
        )
        let upper = CuDisplay.fromCocoa(
            frame: CuRect(x: 1512, y: 500, w: 1920, h: 1080),
            visible: CuRect(x: 1512, y: 500, w: 1920, h: 1080),
            mainHeight: 982)
        #expect(upper.frame == CuRect(x: 1512, y: -598, w: 1920, h: 1080))
    }

    @Test func aWindowBelongsToTheDisplayHoldingItsCentre() {
        let displays = FakeWindows().screens
        #expect(CuWindowLayout.display(for: CuRect(x: 1400, y: 10, w: 400, h: 300), in: displays) == 1)
        #expect(CuWindowLayout.display(for: CuRect(x: -5000, y: 0, w: 10, h: 10), in: displays) == 0)
        #expect(CuWindowLayout.display(for: CuRect(x: 0, y: 0, w: 10, h: 10), in: []) == nil)
    }

    @Test func otherDisplayKeepsTheSizeWhenItFitsAndClampsWhenNot() {
        let displays = FakeWindows().screens
        let big = CuWindowLayout.other(CuRect(x: 1600, y: 0, w: 1920, h: 1080), displays)
        #expect(big == CuRect(x: 0, y: 25, w: 1512, h: 957))
        let small = CuWindowLayout.other(CuRect(x: 0, y: 25, w: 400, h: 300), displays)
        #expect(small == CuRect(x: 1512, y: 0, w: 400, h: 300))
    }
}
