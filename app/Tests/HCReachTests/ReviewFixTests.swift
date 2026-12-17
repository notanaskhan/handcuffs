import Foundation
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// Security review fixes: per-window timeouts and budget, skip reads when decided, bundle id and launch
/// date in the result, and a minimum window size for `ok`.
extension HCReachTests {
    // MARK: Window-state reads (MEDIUM)

    @Test func okSkipsWindowStateReads() throws {
        let ws = workspace([window(onScreen: true, minimized: true)], stageManager: false)
        #expect(try code(ws, ax: 1) == .ok)
        #expect(ws.windowStateCalls.isEmpty)
    }

    /// With Stage Manager on (or unknown) `ok` needs the AX frames (strip check), read once, time-boxed.
    @Test func okWithStageManagerReadsWindowStatesOnce() throws {
        let ws = workspace([window(onScreen: true)], stageManager: true)
        #expect(try code(ws, ax: 1) == .ok)
        #expect(ws.windowStateCalls == [.windowStates(pid: notesPID, timeout: 0.150, budget: 0.300)])
    }

    @Test func undecidedReadsWindowStatesOnceWithTimeoutAndBudget() throws {
        #expect(Reach.windowStateBudget == 0.300)
        let ws = workspace([window(onScreen: false, minimized: true)])
        #expect(try code(ws, ax: 0) == .minimized)
        #expect(ws.windowStateCalls == [.windowStates(pid: notesPID, timeout: 0.150, budget: 0.300)])
    }

    @Test func noWindowStateReadsWhenAXFailsOrTheWindowListIsMissing() throws {
        let failing = workspace([window(onScreen: false, minimized: true)])
        #expect(try check(failing, FakeAXCounter(error: .failed(-25204))).code == .offSpace)
        #expect(failing.windowStateCalls.isEmpty)
        let missing = workspace([window(onScreen: false, minimized: true)])
        missing.windowListAvailable = false
        #expect(try code(missing, ax: 0) == .offSpace)
        #expect(missing.windowStateCalls.isEmpty)
    }

    @Test func windowsLeftUnreadByTheBudgetAreUnknown() throws {
        let ws = workspace([window(onScreen: false, minimized: true, fullscreen: true)])
        ws.statesOverride = []
        #expect(try code(ws, ax: 0) == .offSpace)
    }

    @Test func ambiguousOrMissingBoundsAreUnknown() throws {
        let twins = workspace([window(onScreen: false, minimized: true), window(onScreen: false)])
        #expect(try code(twins, ax: 0) == .offSpace)
        let noBounds = workspace([window(onScreen: false)])
        noBounds.statesOverride = [AXWindowState(bounds: nil, minimized: true, fullscreen: true)]
        #expect(try code(noBounds, ax: 0) == .offSpace)
    }

    /// F023 Rev 2 item 4 changed `collect` to read per attribute (budget checked before each read), so
    /// these two tests drive the per-attribute `read`; what they check is unchanged.
    @Test func collectSetsTheTimeoutOnEachWindowBeforeReadingIt() {
        var log: [String] = []
        let states = WindowStateReads.collect(
            [1, 2, 3], timeout: 0.150, budget: 0.300, start: 0, now: { 0.1 },
            setTimeout: { window, seconds in
                log.append("timeout \(window) \(seconds)")
                return true
            },
            read: { window, attr in
                log.append("read \(window) \(attr)")
                return attr == .position ? .point(Double(window), 0) : attr == .size ? .size(9, 9) : .unknown
            })
        let reads = WindowAttr.allCases.map { "\($0)" }
        #expect(
            log
                == [1, 2, 3].flatMap { window in
                    ["timeout \(window) 0.15"] + reads.map { "read \(window) \($0)" }
                })
        #expect(states.map { $0.bounds?.x } == [1, 2, 3])
    }

    @Test func collectStopsAtTheBudgetAndSkipsWindowsWithoutATimeout() {
        var log: [String] = []
        var now = 0.0
        let states = WindowStateReads.collect(
            [1, 2, 3, 4], timeout: 0.150, budget: 0.300, start: 0, now: { now },
            setTimeout: { window, _ in
                log.append("timeout \(window)")
                return window != 2
            },
            read: { window, attr in
                log.append("read \(window) \(attr)")
                now += 0.05
                return attr == .minimized ? .flag(true) : .unknown
            })
        let all = WindowAttr.allCases.map { "read 1 \($0)" }
        #expect(log == ["timeout 1"] + all + ["timeout 2", "timeout 3", "read 3 position", "read 3 size"])
        #expect(states.map(\.minimized) == [true, nil])
        var late = [0.5].makeIterator()
        let none = WindowStateReads.collect(
            [1], timeout: 0.150, budget: 0.300, start: 0, now: { late.next() ?? 99 },
            setTimeout: { _, _ in true },
            read: { _, _ in .flag(true) })
        #expect(none.isEmpty)
    }

    // MARK: Minimum window size for ok (LOW)

    @Test func tinyOrEmptyWindowsNeverQualifyForOK() throws {
        #expect(try code(workspace([window(onScreen: true, w: 1, h: 1)]), ax: 1) == .offSpace)
        #expect(try code(workspace([window(onScreen: true, w: 1, h: 600)]), ax: 1) == .offSpace)
        #expect(try code(workspace([window(onScreen: true, w: 800, h: 0)]), ax: 1) == .offSpace)
        // Mid-screen (F179 (d): a 2×2 window in the 240 pt edge band is strip-shaped).
        #expect(try code(workspace([window(onScreen: true, x: 600, w: 2, h: 2)]), ax: 1) == .ok)
        let mixed = [window(onScreen: true, w: 1, h: 1), window(onScreen: false, x: 900)]
        #expect(try code(workspace(mixed), ax: 1) == .offSpace)
    }

    // MARK: Bundle id and launch date in the result (LOW)

    @Test func resultCarriesBundleIDAndLaunchDate() throws {
        let ok = try check(workspace([window(onScreen: true)]), FakeAXCounter(count: 1))
        #expect(ok.bundleID == notesID)
        #expect(ok.launchDate == notesLaunch)
        let parked = try check(workspace([window(onScreen: false)]), FakeAXCounter(count: 0))
        #expect(parked.launchDate == notesLaunch)
        let resolved = try check(
            FakeWorkspace(apps: [notesApp(pid: 812)], windows: [window(pid: 812, onScreen: true)]),
            FakeAXCounter(count: 1), pid: nil)
        #expect(resolved.launchDate == notesLaunch)
        #expect(ok.reconciled(walkedRootWindows: 0).launchDate == notesLaunch)
        #expect(ok.reconciled(walkedRootWindows: 0).bundleID == notesID)
    }

    @Test func unverifiedResultsHaveNoLaunchDate() throws {
        let gone = try check(FakeWorkspace(apps: []), FakeAXCounter(count: 1))
        #expect(gone.bundleID == notesID)
        #expect(gone.launchDate == nil)
        let ambiguous = try check(
            FakeWorkspace(apps: [notesApp(pid: 812), notesApp(pid: 813)]), FakeAXCounter(count: 1), pid: nil)
        #expect(ambiguous.launchDate == nil)
        let reused = try check(
            FakeWorkspace(apps: [RunningApp(pid: notesPID, bundleID: "com.apple.Safari", name: "Safari")]),
            FakeAXCounter(count: 1))
        #expect(reused.launchDate == nil)
    }

    @Test func assemblerTurnsABundleMismatchIntoNotRunning() throws {
        let ok = try check(workspace([window(onScreen: true)]), FakeAXCounter(count: 1))
        let element = Element(
            ref: "e1", role: "AXButton", label: "SENTINEL", value: nil, near: nil,
            frame: Rect(x: 1, y: 2, w: 3, h: 4), flags: [], fingerprint: "fp_00000000000000a1", secure: false,
            container: .none)
        let body = ObservationGate.assemble(
            gen: 3, app: AppRef(bundleId: "com.apple.Safari", pid: Int(notesPID), name: "Safari"), reach: ok,
            window: WindowInfo(title: "SENTINEL", frame: Rect(x: 0, y: 0, w: 9, h: 9)), capability: .axRich,
            elements: [element], truncated: true, walkUs: 9)
        #expect(body.reach == .notRunning)
        #expect(body.app.pid == nil)
        #expect(body.app.bundleId == "com.apple.Safari")
        #expect(body.elements.isEmpty)
        #expect(body.window == nil)
        let line = try HCMessage(
            id: HCMessage.makeID(), agent: "agt_fixture", tsNs: 1, body: .observation(body)
        )
        .encodeCanonical()
        #expect(!String(decoding: line, as: UTF8.self).contains("SENTINEL"))
    }

    @Test func realWorkspaceTimesOutEachWindowAndCarriesLaunchDate() throws {
        let name = "Real" + "Workspace"
        let text = try ReachPaths.read(ReachPaths.sources.appendingPathComponent("\(name).swift"))
            .split(separator: "\n").map { line in
                line.range(of: "//").map { String(line[..<$0.lowerBound]) } ?? String(line)
            }
            .joined(separator: "\n")
        #expect(text.contains("AXUIElementSetMessagingTimeout(window"))
        #expect(text.contains("WindowStateReads.collect("))
        #expect(text.contains("app.launchDate"))
    }
}
