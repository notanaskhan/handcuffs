import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// Stage Manager strip (human batch A, 2026-12-17, macOS 27.2): an app parked in the strip still reports
/// one normal AX window, and its only on-screen layer-0 CG window is the strip thumbnail. That must be
/// `off_stage`, never `ok`. Fakes only.
extension HCReachTests {
    /// The AX frame batch A read for FixtureApp's window.
    private static let axFrame = Rect(x: 51, y: 207, w: 900, h: 732)
    /// The on-screen CG bounds batch A read while it sat in the strip (partly off the left edge).
    private static let thumbnail = Rect(x: -177, y: 238, w: 95, h: 115)

    private static func cg(_ bounds: Rect, onScreen: Bool = true) -> FakeWindow {
        FakeWindow(
            facts: WindowFacts(ownerPID: notesPID, onScreen: onScreen, layer: 0, bounds: bounds, alpha: 1.0))
    }

    private static func ax(_ bounds: Rect?, minimized: Bool? = false) -> AXWindowState {
        AXWindowState(bounds: bounds, minimized: minimized, fullscreen: false)
    }

    /// The batch A window list: the thumbnail plus the off-screen 64×64 and 1800×39 helpers.
    private static func stripWorkspace(stageManager: Bool? = true) -> FakeWorkspace {
        let ws = workspace(
            [
                cg(thumbnail), cg(Rect(x: 0, y: 0, w: 64, h: 64), onScreen: false),
                cg(Rect(x: 0, y: 0, w: 1800, h: 39), onScreen: false),
            ], stageManager: stageManager)
        ws.statesOverride = [ax(axFrame)]
        return ws
    }

    @Test func stripThumbnailIsOffStageNotOK() throws {
        #expect(try code(Self.stripWorkspace(), ax: 1) == .offStage)
    }

    @Test func stripThumbnailWithStageManagerUnknownIsNeverOK() throws {
        #expect(try code(Self.stripWorkspace(stageManager: nil), ax: 1) == .offSpace)
    }

    @Test func thumbnailFullyOnDisplayIsStillOffStage() throws {
        let ws = workspace([Self.cg(Rect(x: 8, y: 238, w: 95, h: 115))], stageManager: true)
        ws.statesOverride = [Self.ax(Self.axFrame)]
        #expect(try code(ws, ax: 1) == .offStage)
    }

    @Test func onStageWindowMatchingItsAXFrameIsOK() throws {
        let ws = workspace([Self.cg(Self.axFrame)], stageManager: true)
        ws.statesOverride = [Self.ax(Self.axFrame)]
        #expect(try code(ws, ax: 1) == .ok)
        let unknown = workspace([Self.cg(Self.axFrame)], stageManager: nil)
        unknown.statesOverride = [Self.ax(Self.axFrame)]
        #expect(try code(unknown, ax: 1) == .ok)
    }

    @Test func onStageWindowWithSmallFrameDriftIsOK() throws {
        // A few points of rounding or a title-bar inset is still the same window.
        let ws = workspace([Self.cg(Rect(x: 51, y: 207, w: 900, h: 760))], stageManager: true)
        ws.statesOverride = [Self.ax(Self.axFrame)]
        #expect(try code(ws, ax: 1) == .ok)
    }

    @Test func stageManagerOffKeepsTheFastPathWithoutAXStateReads() throws {
        // F179 (d): the fast path needs window-server stage evidence; a thumbnail is none, even when the
        // (app-writable) preference says Stage Manager is off.
        let honest = workspace([Self.cg(Self.axFrame)], stageManager: false)
        honest.statesOverride = [Self.ax(Self.axFrame)]
        #expect(try code(honest, ax: 1) == .ok)
        #expect(honest.windowStateCalls.isEmpty)
        let ws = workspace([Self.cg(Self.thumbnail)], stageManager: false)
        ws.statesOverride = [Self.ax(Self.axFrame)]
        #expect(try code(ws, ax: 1) != .ok)
    }

    @Test func stageCheckReadsAXStatesOnceAndTheWindowListOnce() throws {
        let ws = Self.stripWorkspace()
        _ = try code(ws, ax: 1)
        #expect(ws.windowStateCalls.count == 1)
        #expect(ws.calls.filter { $0 == .windows(notesPID) }.count == 1)
    }

    @Test func severalWindowsAllInTheStripAreOffStage() throws {
        let ws = workspace(
            [Self.cg(Self.thumbnail), Self.cg(Rect(x: -177, y: 380, w: 95, h: 80))], stageManager: true)
        ws.statesOverride = [Self.ax(Self.axFrame), Self.ax(Rect(x: 300, y: 100, w: 700, h: 500))]
        #expect(try code(ws, ax: 2) == .offStage)
    }

    @Test func oneOfSeveralWindowsOnStageIsOK() throws {
        let second = Rect(x: 300, y: 100, w: 700, h: 500)
        let ws = workspace([Self.cg(Self.thumbnail), Self.cg(second)], stageManager: true)
        ws.statesOverride = [Self.ax(Self.axFrame), Self.ax(second)]
        #expect(try code(ws, ax: 2) == .ok)
    }

    @Test func similarSizedThumbnailThatDoesNotOverlapTheFrameIsOffStage() throws {
        // A small window's thumbnail can be close in size; it must also sit on the window's frame.
        let ws = workspace([Self.cg(Rect(x: -177, y: 238, w: 95, h: 115))], stageManager: true)
        ws.statesOverride = [Self.ax(Rect(x: 400, y: 300, w: 100, h: 120))]
        #expect(try code(ws, ax: 1) == .offStage)
    }

    @Test func unreadableAXFramesNeverCorroborateOK() throws {
        let ws = workspace([Self.cg(Self.axFrame)], stageManager: true)
        ws.statesOverride = []
        #expect(try code(ws, ax: 1) == .offStage)
        ws.statesOverride = [Self.ax(nil, minimized: nil)]
        #expect(try code(ws, ax: 1) == .offStage)
        let unknown = workspace([Self.cg(Self.axFrame)], stageManager: nil)
        unknown.statesOverride = []
        #expect(try code(unknown, ax: 1) == .offSpace)
    }

    @Test func degenerateAXFramesNeverCorroborateOK() throws {
        let ws = workspace([Self.cg(Self.axFrame)], stageManager: true)
        ws.statesOverride = [Self.ax(Rect(x: 51, y: 207, w: 0, h: 0))]
        #expect(try code(ws, ax: 1) == .offStage)
    }

    @Test func emptyWindowListWithAXWindowsStaysOffSpace() throws {
        let ws = workspace([], stageManager: true)
        ws.statesOverride = [Self.ax(Self.axFrame)]
        #expect(try code(ws, ax: 1) == .offSpace)
    }

    @Test func minimizedInStageManagerStaysMinimized() throws {
        let ws = workspace([Self.cg(Self.axFrame, onScreen: false)], stageManager: true)
        ws.statesOverride = [Self.ax(Self.axFrame, minimized: true)]
        #expect(try code(ws, ax: 1) == .minimized)
    }

    @Test func onStageRuleMatchesTheBatchAFigures() {
        #expect(!Reach.onStage(visible: [Self.thumbnail], axFrames: [Self.axFrame]))
        #expect(Reach.onStage(visible: [Self.axFrame], axFrames: [Self.axFrame]))
        #expect(!Reach.onStage(visible: [Self.axFrame], axFrames: []))
        #expect(!Reach.onStage(visible: [], axFrames: [Self.axFrame]))
    }
}
