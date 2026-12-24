import Foundation
import HCInput
import HCProtocol
import HCReach
import HCStop
import Testing

@testable import HCAppCore
@testable import HCClient

/// Phase A (general-agent.md § 7 last bullet; ADR 0068 amendment 2026-12-24): Atlas's own windows never count as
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
        #expect(ours(.mouse, [Self.card, Self.page]))  // the Allow click on Atlas's card
        #expect(ours(.mouse, [Self.cursor, Self.column, Self.page]))  // the step column (its Stop)
        #expect(!ours(.mouse, [Self.cursor, Self.page]))  // the overlay lets the click through: the user's
        #expect(!ours(.mouse, [Self.page, Self.card]))
        #expect(!ours(.mouse, nil) && !ours(.mouse, [Self.card], at: nil))  // unknown: the user's
        #expect(ours(.key, nil, focused: Self.app))  // typing in Atlas's task bar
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
        #expect(OwnApps.current(appPIDs: [Self.app]).pids.contains(Self.app))
        #expect(OwnApps.current(appPIDs: []).bundleIDs.contains("dev.handcuffs.app"))
    }
}

/// Phase A: the agent's click and Atlas's own windows (CuInput's cover check), on CuRig.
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

    @Test func overTheClickThroughColumnTheClickWaitsForItsHoverCheck() throws {
        let rig = CuRig()
        rig.cover = .passThrough
        let got = rig.run(try rig.message("left_click", args: ["point": ["x": 5, "y": 5]]))
        #expect((try? got.get()) != nil && rig.sink.events.map(\.down) == [true, false])
        #expect(rig.slept.first == CuInput.ownSettleMs)
        let clear = CuRig()
        _ = clear.run(try clear.message("left_click", args: ["point": ["x": 5, "y": 5]]))
        #expect(!clear.slept.contains(CuInput.ownSettleMs))  // no wait when nothing of ours is there
    }
}
