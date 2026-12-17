import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// F179 (d), docs/sprints/F179.md § 5 row 5, R5, R7, R8, R13: stage evidence comes from the window server and
/// the displays, never from the app's own AX frames. Fakes only.
extension HCReachTests {
    static let mainDisplay = Rect(x: 0, y: 0, w: 1512, h: 982)
    static let leftDisplay = Rect(x: -1920, y: 0, w: 1920, h: 1080)
    static let fixtureFrame = Rect(x: 51, y: 207, w: 900, h: 732)

    static func ws(_ bounds: Rect, alpha: Double? = 1.0, onScreen: Bool = true, layer: Int = 0) -> FakeWindow
    {
        FakeWindow(
            facts: WindowFacts(
                ownerPID: notesPID, onScreen: onScreen, layer: layer, bounds: bounds, alpha: alpha))
    }

    /// One window, its AX frame forged or honest, Stage Manager as given.
    static func scene(
        _ window: FakeWindow, axFrame: Rect, stageManager: Bool? = true, displays: [Rect]? = [mainDisplay]
    ) -> FakeWorkspace {
        let w = workspace([window], stageManager: stageManager)
        w.displayFrames = displays
        w.statesOverride = [AXWindowState(bounds: axFrame, minimized: false, fullscreen: false)]
        return w
    }

    static func evidence(_ bounds: Rect, alpha: Double? = 1.0, displays: [Rect] = [mainDisplay]) -> [Rect] {
        Reach.stageEvidence(windows: [ws(bounds, alpha: alpha).facts], pid: notesPID, displays: displays)
    }

    // MARK: the forged thumbnail (step 5)

    @Test func aForgedAXFrameEqualToTheStripThumbnailIsOffStage() throws {
        let thumbnail = Rect(x: -177, y: 238, w: 95, h: 115)
        #expect(try code(Self.scene(Self.ws(thumbnail), axFrame: thumbnail), ax: 1) == .offStage)
        let inBand = Rect(x: 8, y: 300, w: 95, h: 115)
        #expect(try code(Self.scene(Self.ws(inBand), axFrame: inBand), ax: 1) == .offStage)
    }

    @Test func anHonestOnStageWindowIsOK() throws {
        #expect(try code(Self.scene(Self.ws(Self.fixtureFrame), axFrame: Self.fixtureFrame), ax: 1) == .ok)
    }

    @Test func stageManagerOffCannotSkipTheStripTest() throws {
        let thumbnail = Rect(x: -177, y: 238, w: 95, h: 115)
        let w = Self.scene(Self.ws(thumbnail), axFrame: thumbnail, stageManager: false)
        #expect(try code(w, ax: 1) != .ok)
    }

    @Test func invisibleOrUnreadableWindowsAreNoEvidence() throws {
        for alpha: Double? in [0.0, 0.49, nil] {
            let w = Self.scene(Self.ws(Self.fixtureFrame, alpha: alpha), axFrame: Self.fixtureFrame)
            #expect(try code(w, ax: 1) != .ok, "alpha \(String(describing: alpha))")
        }
        #expect(Self.evidence(Self.fixtureFrame, alpha: 0.5) == [Self.fixtureFrame])
        #expect(Self.evidence(Self.fixtureFrame, alpha: 0.49).isEmpty)
    }

    @Test func unreadableDisplaysAreNoEvidence() throws {
        let w = Self.scene(Self.ws(Self.fixtureFrame), axFrame: Self.fixtureFrame, displays: nil)
        #expect(try code(w, ax: 1) != .ok)
        #expect(
            Reach.stageEvidence(windows: [Self.ws(Self.fixtureFrame).facts], pid: notesPID, displays: [])
                .isEmpty)
    }

    @Test func smallHonestWindowsMidScreenOrAtTheTopAndBottomCount() throws {
        for frame in [
            Rect(x: 600, y: 400, w: 200, h: 150), Rect(x: 600, y: 0, w: 200, h: 150),
            Rect(x: 600, y: 832, w: 200, h: 150),
        ] {
            #expect(try code(Self.scene(Self.ws(frame), axFrame: frame), ax: 1) == .ok, "\(frame)")
        }
    }

    /// R7: the documented false negative, with Stage Manager on and off.
    @Test func smallWindowsHuggingTheLeftEdgeAreTreatedAsStrip() throws {
        let frame = Rect(x: 0, y: 300, w: 200, h: 150)
        #expect(try code(Self.scene(Self.ws(frame), axFrame: frame, stageManager: true), ax: 1) == .offStage)
        #expect(try code(Self.scene(Self.ws(frame), axFrame: frame, stageManager: false), ax: 1) == .offSpace)
    }

    @Test func aTallNarrowWindowAtTheEdgeCounts() throws {
        let frame = Rect(x: 0, y: 0, w: 200, h: 900)
        #expect(try code(Self.scene(Self.ws(frame), axFrame: frame), ax: 1) == .ok)
    }

    // MARK: multi-display and boundaries (R5)

    @Test func aForgedThumbnailOnALeftSecondaryDisplayIsOffStage() throws {
        let displays = [Self.mainDisplay, Self.leftDisplay]
        for thumbnail in [Rect(x: -177, y: 238, w: 95, h: 115), Rect(x: -1900, y: 238, w: 95, h: 115)] {
            let w = Self.scene(Self.ws(thumbnail), axFrame: thumbnail, displays: displays)
            #expect(try code(w, ax: 1) == .offStage, "\(thumbnail)")
        }
    }

    @Test func aThumbnailStraddlingTheLeftEdgeIsStripShaped() {
        // 58% on the display, inside its left band once clipped.
        #expect(Self.evidence(Rect(x: -40, y: 300, w: 95, h: 115)).isEmpty)
    }

    @Test func aStripOnTheRightEdgeIsStripShaped() throws {
        let thumbnail = Rect(x: 1410, y: 300, w: 95, h: 115)
        #expect(Self.evidence(thumbnail).isEmpty)
        #expect(try code(Self.scene(Self.ws(thumbnail), axFrame: thumbnail), ax: 1) == .offStage)
    }

    @Test func aWindowAcrossTwoDisplaysIsJudgedOnItsLargerShare() {
        let displays = [Self.mainDisplay, Self.leftDisplay]
        let split4654 = Rect(x: -368, y: 100, w: 800, h: 600)  // 46% left, 54% main
        #expect(Self.evidence(split4654, displays: displays) == [split4654])
        let split5050 = Rect(x: -400, y: 100, w: 800, h: 600)
        #expect(Self.evidence(split5050, displays: displays) == [split5050])
        let small4951 = Rect(x: -49, y: 300, w: 100, h: 100)  // 51% on main, inside its left band
        #expect(Self.evidence(small4951, displays: displays).isEmpty)
    }

    /// I4 / mutant M32: a full-size window mostly off every display is no evidence (any overlap is not enough).
    @Test func aLargeWindowMostlyOffEveryDisplayIsNoEvidence() throws {
        let frame = Rect(x: -850, y: 100, w: 900, h: 732)  // 50 of 900 pt on the main display
        #expect(Self.evidence(frame).isEmpty)
        #expect(try code(Self.scene(Self.ws(frame), axFrame: frame, stageManager: false), ax: 1) != .ok)
    }

    /// I4 / mutant M23: the share is judged per display, never against the union of displays.
    @Test func aWindowSplitFortyFortyWithTwentyOffScreenIsNoEvidence() throws {
        let displays = [Rect(x: 0, y: 0, w: 1000, h: 1000), Rect(x: 1000, y: 0, w: 400, h: 1000)]
        let frame = Rect(x: 600, y: 100, w: 1000, h: 600)  // 40% on each display, 20% off screen
        #expect(Self.evidence(frame, displays: displays).isEmpty)
        let w = Self.scene(Self.ws(frame), axFrame: frame, stageManager: false, displays: displays)
        #expect(try code(w, ax: 1) != .ok)
    }

    @Test func stageManagerOffWithAFullSizeWindowOnTheSecondaryDisplayIsOK() throws {
        let frame = Rect(x: -1920, y: 0, w: 1920, h: 1080)
        let w = Self.scene(
            Self.ws(frame), axFrame: frame, stageManager: false,
            displays: [Self.mainDisplay, Self.leftDisplay])
        #expect(try code(w, ax: 1) == .ok)
    }

    @Test func theSizeAndBandBoundaries() {
        #expect(Self.evidence(Rect(x: 0, y: 300, w: 240, h: 240)).isEmpty)  // 240 × 240 in the band
        let wide = Rect(x: 0, y: 300, w: 241, h: 100)
        #expect(Self.evidence(wide) == [wide])  // 241 wide: not a thumbnail shape
        let inside = Rect(x: 240 - 95, y: 300, w: 95, h: 115)  // ends exactly at the band's edge
        #expect(Self.evidence(inside).isEmpty)
        let past = Rect(x: 240 - 95 + 1, y: 300, w: 95, h: 115)  // one point past it
        #expect(Self.evidence(past) == [past])
    }

    // MARK: strip-to-stage animation frames (R13, live F052 trace)

    @Test func animationFramesAreEvidenceButNotOnStage() throws {
        for frame in [Rect(x: -45, y: 224, w: 276, h: 276), Rect(x: 23, y: 207, w: 484, h: 429)] {
            #expect(Self.evidence(frame) == [frame], "\(frame) is window-server evidence")
            #expect(try code(Self.scene(Self.ws(frame), axFrame: Self.fixtureFrame), ax: 1) == .offStage)
        }
        let resting = Rect(x: -137, y: 235, w: 138, h: 158)
        #expect(Self.evidence(resting).isEmpty)  // mostly off every display
        #expect(try code(Self.scene(Self.ws(resting), axFrame: Self.fixtureFrame), ax: 1) == .offStage)
        let arrived = Rect(x: 40, y: 198, w: 655, h: 556)  // the trace's first on_stage=true (53%)
        #expect(try code(Self.scene(Self.ws(arrived), axFrame: Self.fixtureFrame), ax: 1) == .ok)
    }

    @Test func reachableNowSeesTheSameAnimationFrames() {
        let frames: [(Rect, ReachNow)] = [
            (Rect(x: -45, y: 224, w: 276, h: 276), .notYet), (Rect(x: 23, y: 207, w: 484, h: 429), .notYet),
            (Rect(x: -137, y: 235, w: 138, h: 158), .notYet),
            (Rect(x: 40, y: 198, w: 655, h: 556), .reachable),
        ]
        for (frame, expected) in frames {
            let w = Self.scene(Self.ws(frame), axFrame: Self.fixtureFrame)
            let now = Reach.reachableNow(
                pid: notesPID, bundleID: notesID, launchDate: notesLaunch, workspace: w,
                ax: FakeAXCounter(count: 1), axTimeout: 0.02)
            #expect(now == expected, "\(frame)")
        }
    }

    /// R8: a forged thumbnail never becomes reachable through the bring-forward poll either.
    @Test func aBringForwardNeverReachesAForgedThumbnail() {
        let s = BringForwardScenario()
        let thumbnail = Rect(x: -177, y: 238, w: 95, h: 115)
        s.timeline.at(.milliseconds(30)) { [workspace = s.workspace, ax = s.ax] in
            workspace.windowsByPID[notesPID] = [Self.ws(thumbnail)]
            workspace.statesOverride = [AXWindowState(bounds: thumbnail, minimized: false, fullscreen: false)]
            ax.result = .success(1)
        }
        let report = s.run()
        #expect(report.outcome == .timedOut && report.span.reachUs == nil)
        #expect(report.span.restore == .restored && s.front == BringForwardScenario.home)
    }
}
