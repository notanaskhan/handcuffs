import Foundation
import HCInput
import HCProtocol
import HCReach
import HCStop
import Testing

@testable import HCAppCore
@testable import HCClient

/// Phase A (general-agent.md § 7 last bullet; ADR 0068 amendment 2026-12-24): Housefly's own windows never count as
/// the user taking over, never hide the app under them from the hit-test, and never take an agent's click.
/// Window lists and pointers are fakes.
struct OwnWindowsTests {
    static let me: Int32 = 10  // this client (the cursor overlay)
    static let app: Int32 = 20  // the menu-bar app (caption, step column, cards)
    static let chrome: Int32 = 30
    static let own: Set<Int32> = [me, app]

    static func window(_ pid: Int32, layer: Int = 0, x: Int = 0, w: Int = 1000, alpha: Double? = 1)
        -> WindowFacts
    {
        WindowFacts(
            ownerPID: pid, onScreen: true, layer: layer, bounds: Rect(x: x, y: 0, w: w, h: 800), alpha: alpha)
    }
    static let point = InputPoint(x: 900, y: 20)
    static let cursor = window(me, layer: 25, x: 880, w: 40)
    static let column = window(app, layer: OwnWindows.passThroughLayer, x: 800, w: 200)
    static let card = window(app, layer: 26, x: 600, w: 400)
    static let page = window(chrome)

    @Test func theHitTestJudgesTheAppUnderAllOfOurWindows() {
        let list = [Self.cursor, Self.card, Self.column, Self.page]
        #expect(OwnWindows.topOther(at: Self.point, windows: list, own: Self.own)?.ownerPID == Self.chrome)
        let hidden = [Self.window(Self.app, alpha: 0), Self.page]
        #expect(OwnWindows.topOther(at: Self.point, windows: hidden, own: [])?.ownerPID == Self.chrome)
    }

    // 2026-12-25 (live: a chat app's transparent layer-20 notification window over the right half of the screen)
    static let chat: Int32 = 40
    static let notifier = window(chat, layer: 20, x: 600, w: 400)  // alpha 1: the window list can't tell

    @Test func aClickThroughWindowAboveTheNormalLayerIsPassedOverWhenTheHitTestSaysSo() {
        var asked = 0
        func target(_ list: [WindowFacts], hit: Int32?) -> Int32? {
            OwnWindows.clickTarget(at: Self.point, windows: list, own: Self.own) {
                asked += 1
                return hit
            }?.ownerPID
        }
        #expect(target([Self.notifier, Self.page], hit: Self.chrome) == Self.chrome)
        // ours over it too (the cursor, the step column): handled as before, the click still reaches Chrome
        #expect(
            target([Self.cursor, Self.column, Self.notifier, Self.page], hit: Self.chrome) == Self.chrome)
        // it takes clicks (the hit test answers its owner), or there is no answer: it blocks
        #expect(target([Self.notifier, Self.page], hit: Self.chat) == Self.chat)
        #expect(target([Self.notifier, Self.page], hit: nil) == Self.chat)
        // the answer is ours (a card under the point): never used to pass over another app's window
        #expect(target([Self.notifier, Self.card, Self.page], hit: Self.app) == Self.chat)
        // the answered app has no window under the point: the window list wins
        #expect(
            target([Self.notifier, Self.window(Self.chrome, x: 0, w: 100)], hit: Self.chrome) == Self.chat)
        asked = 0
        // a normal (layer 0) window on top: the hit test isn't even asked
        #expect(target([Self.window(Self.chat), Self.page], hit: Self.chrome) == Self.chat && asked == 0)
        #expect(target([Self.page, Self.notifier], hit: Self.chat) == Self.chrome && asked == 0)
    }

    @Test func anOpaqueNormalWindowBetweenStillBlocks() {
        let other: Int32 = 50
        let list = [Self.notifier, Self.window(other), Self.page]
        #expect(
            OwnWindows.clickTarget(at: Self.point, windows: list, own: Self.own) { Self.chrome }?.ownerPID
                == Self.chat)
        // transparent (alpha 0) windows stay skipped without asking anything
        let hidden = [Self.window(Self.chat, layer: 20, alpha: 0), Self.page]
        #expect(
            OwnWindows.clickTarget(at: Self.point, windows: hidden, own: Self.own) { nil }?.ownerPID
                == Self.chrome)
    }

    @Test func coverTellsAClickThroughColumnFromAWindowThatTakesClicks() {
        func cover(_ list: [WindowFacts]) -> OwnWindows.Cover {
            OwnWindows.cover(at: Self.point, windows: list, own: Self.own, selfPID: Self.me)
        }
        #expect(cover([Self.cursor, Self.page]) == .none)  // the overlay: never a click target, no wait
        #expect(cover([Self.cursor, Self.column, Self.page]) == .passThrough)
        #expect(cover([Self.column, Self.card, Self.page]) == .blocking)
        #expect(cover([Self.page, Self.card]) == .none)  // under the page: not in the way
        #expect(cover([Self.window(Self.app, layer: 3), Self.page]) == .blocking)  // the task bar
        #expect(cover([Self.window(Self.app, x: 0, w: 100), Self.page]) == .none)  // elsewhere
    }

    @Test func aClickOrKeyOnOurWindowIsNotTheUser() {
        func ours(
            _ kind: UserInputKind, _ list: [WindowFacts]?, focused: Int32? = nil, at: InputPoint? = Self.point
        )
            -> Bool
        {
            OwnWindows.userInputIsOurs(
                kind, pointer: at, windows: list, focusedPID: focused, own: Self.own, selfPID: Self.me)
        }
        #expect(ours(.mouse, [Self.card, Self.page]))  // the Allow click on Housefly's card
        // security pass MEDIUM (b): the column may let the click through to the page: the user's
        #expect(!ours(.mouse, [Self.cursor, Self.column, Self.page]))
        #expect(ours(.mouse, [Self.column, Self.card, Self.page]))  // the card under it still is ours
        #expect(!ours(.mouse, [Self.cursor, Self.page]))  // the overlay lets the click through: the user's
        #expect(!ours(.mouse, [Self.page, Self.card]))
        #expect(!ours(.mouse, nil) && !ours(.mouse, [Self.card], at: nil))  // unknown: the user's
        #expect(ours(.key, nil, focused: Self.app))  // typing in Housefly's task bar
        #expect(!ours(.key, [Self.card], focused: Self.chrome) && !ours(.key, nil))
    }

    @Test func theFilterUsesAFreshSnapshotAndNeverReadsOnEveryEvent() {
        let reads = Box(0)
        let clock = Box<Int64>(0)
        let filter = OwnInputFilter(
            own: { Self.own }, pointer: { Self.point },
            windows: {
                reads.update { $0 += 1 }
                return [Self.card, Self.page]
            }, focused: { Self.chrome }, now: { clock.get }, selfPID: Self.me, refresh: { $0() })
        #expect(filter.isOurs(.mouse) && !filter.isOurs(.key))
        clock.update { $0 += OwnInputFilter.refreshNs - 1 }
        #expect(filter.isOurs(.mouse) && reads.get == 1)
        clock.update { $0 += 1 }
        _ = filter.isOurs(.mouse)
        #expect(reads.get == 2)
    }

    /// Security pass HIGH 1: a snapshot older than `maxAgeNs` (the refresh is async) never makes input ours.
    @Test func aStaleSnapshotIsTheUsersInput() {
        let clock = Box<Int64>(0)
        let pending = Box<[@Sendable () -> Void]>([])
        let filter = OwnInputFilter(
            own: { Self.own }, pointer: { Self.point }, windows: { [Self.card, Self.page] },
            focused: { Self.app }, now: { clock.get }, selfPID: Self.me,
            refresh: { work in pending.update { $0.append(work) } })
        #expect(!filter.isOurs(.key))  // no snapshot yet: the user's
        for work in pending.get { work() }  // taken at 0: the task bar had the keyboard
        pending.update { $0 = [] }
        #expect(filter.isOurs(.key) && filter.isOurs(.mouse))
        clock.update { $0 = 10_000_000_000 }  // 10 s of quiet; the refresh it starts hasn't come back
        #expect(!filter.isOurs(.key) && !filter.isOurs(.mouse))
        #expect(pending.get.count == 1)  // and one refresh is on its way
        let queued = Box<[@Sendable () -> Void]>([])
        let late = OwnInputFilter(
            own: { Self.own }, pointer: { Self.point }, windows: { [Self.card] },
            focused: {
                clock.update { $0 += OwnInputFilter.maxAgeNs + 1 }  // a slow AX read
                return Self.app
            }, now: { clock.get }, selfPID: Self.me, refresh: { work in queued.update { $0.append(work) } })
        _ = late.isOurs(.key)
        for work in queued.get { work() }  // the snapshot is dated from when its reads began
        #expect(!late.isOurs(.key))
    }

    @Test func unknownReadsAreTheUsers() {
        let none = OwnInputFilter(
            own: { Self.own }, pointer: { nil }, windows: { nil }, focused: { nil }, now: { 0 },
            selfPID: Self.me,
            refresh: { $0() })
        #expect(!none.isOurs(.key) && !none.isOurs(.mouse))
        let later = OwnInputFilter(
            own: { Self.own }, pointer: { Self.point }, windows: { [Self.card] }, focused: { nil },
            now: { 0 },
            refresh: { _ in })  // the snapshot hasn't come yet: the input is the user's
        #expect(!later.isOurs(.mouse))
    }

    @Test func screenOwnerIgnoresInputThatWentToOurWindows() {
        let told = Box(0)
        let ours = Box(true)
        let owner = ScreenOwner(
            now: { 0 }, notify: { _ in told.update { $0 += 1 } }, isOurs: { _ in ours.get })
        owner.note(.mouse)
        #expect(!owner.userActive() && told.get == 0 && owner.typingPaused())
        ours.update { $0 = false }
        owner.note(.key)
        #expect(owner.userActive() && told.get == 1)
    }

    @Test func theSharedConstantsMatchTheAppSide() {
        #expect(PanelHover.layer == OwnWindows.passThroughLayer)
        #expect(PanelHover.agentMarker == EventMarker.value)
        #expect(OwnApps.current(appPIDs: [Self.app]).pids.contains(Self.app))
        #expect(OwnApps.current(appPIDs: []).bundleIDs.contains("dev.handcuffs.app"))
    }
}

/// Phase A: the agent's click and Housefly's own windows (CuInput's cover check), on CuRig.
struct CuOwnWindowTests {
    @Test func aWindowOfOursThatTakesClicksIsWaitedForNeverClicked() throws {
        let rig = CuRig()
        rig.cover = .blocking
        let got = rig.run(try rig.message("left_click", args: ["point": ["x": 5, "y": 5]]))
        #expect(got.failureValue == .busy && rig.sink.events.isEmpty)
        let drag = CuRig()
        drag.cover = .blocking
        drag.coverBelowX = 500  // only the drag's end is under it
        let dragged = drag.run(
            try drag.message(
                "left_click_drag", args: ["point": ["x": 900, "y": 5], "to": ["x": 5, "y": 5]]))
        #expect(dragged.failureValue == .busy && drag.sink.events.isEmpty)
    }

    /// The column hid itself for the click (gone from the list's visible windows): the click goes through.
    @Test func overTheClickThroughColumnTheClickWaitsForItsHoverCheck() throws {
        let rig = CuRig()
        // the guard, before the step-aside poll, after one poll, at the down
        rig.coverSequence = [.none, .passThrough, .none, .none]
        let got = rig.run(try rig.message("left_click", args: ["point": ["x": 5, "y": 5]]))
        #expect((try? got.get()) != nil && rig.sink.events.map(\.down) == [true, false])
        // engine R3 item 4: one poll, then on as soon as the column has stepped aside (no fixed 80 ms)
        #expect(rig.slept.first == CuInput.ownPollMs && !rig.slept.contains(CuInput.ownSettleMs))
        let clear = CuRig()
        _ = clear.run(try clear.message("left_click", args: ["point": ["x": 5, "y": 5]]))
        #expect(!clear.slept.contains(CuInput.ownPollMs))  // no wait when nothing of ours is there
    }

    /// Security pass HIGH 2: still visible at the point after the settle (the user's pointer rests on it, or its
    /// tick hasn't run): it may take the click, so nothing posts. Also mid double-click and for scroll and drag.
    @Test func ourColumnStillThereAfterTheSettleIsNeverClicked() throws {
        let rig = CuRig()
        rig.cover = .passThrough
        #expect(
            rig.run(try rig.message("left_click", args: ["point": ["x": 5, "y": 5]])).failureValue == .busy)
        #expect(rig.sink.events.isEmpty)
        let twice = CuRig()
        twice.coverSequence = [.none, .none, .none, .passThrough]  // appears before the second click
        let got = twice.run(try twice.message("double_click", args: ["point": ["x": 5, "y": 5]]))
        #expect(got.failureValue == .busy && twice.sink.events.map(\.down) == [true, false])
        #expect(twice.ledger.held.isEmpty)
        let scroll = CuRig()
        scroll.cover = .passThrough
        let scrolled = scroll.run(
            try scroll.message(
                "scroll", args: ["point": ["x": 5, "y": 5], "direction": "down", "amount": 2]))
        #expect(scrolled.failureValue == .busy && scroll.sink.motions.isEmpty)
        let drag = CuRig()
        drag.cover = .passThrough
        drag.coverBelowX = 100  // the start is under the column
        let dragged = drag.run(
            try drag.message(
                "left_click_drag", args: ["point": ["x": 5, "y": 5], "to": ["x": 900, "y": 5]]))
        #expect(dragged.failureValue == .busy && drag.sink.events.isEmpty)
    }
}

/// Security pass MEDIUM (a): only an ancestor of this client running as our bundle id is the menu-bar app.
struct OwnAppsAncestryTests {
    @Test func aStrangerClaimingOurBundleIDIsNotOurs() {
        let bundles: [Int32: String] = [
            50: "dev.handcuffs.app", 60: "com.apple.Terminal", 70: "dev.handcuffs.app",
        ]
        // 70 claims our bundle id but is not an ancestor
        #expect(OwnApps.appPIDs(ancestors: [40, 50, 60]) { bundles[$0] } == [50])
        #expect(OwnApps.appPIDs(ancestors: [40, 60]) { bundles[$0] }.isEmpty)  // a CLI tree: no app
        #expect(OwnApps.ancestors(of: getpid()).first == getppid())
    }
}
