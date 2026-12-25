import Foundation
import HCAccess
import HCProtocol
import Testing

@testable import HCClient

/// § 10.6 slow navigations (Release 2): Chrome leaves the old web area answering with its old address after a
/// navigation replaced it, and shows nothing before the new page commits. The verifier re-finds the web area
/// on every poll and waits while a navigation is pending.
@Suite struct MapNavigationTests {
    /// A page with a link (10) on web area 3; `judge` polls `facts` against the fake, `step` runs before each
    /// poll with the time waited so far.
    func run(
        _ ax: FakeMapAX, _ expected: MapExpected = .page, step: @escaping (Int, FakeMapAX) -> Void
    ) throws -> (MapActOutcome, MapEffect, Int) {
        let reader = mapReader(ax)
        guard case .map(let snap) = reader.build(pid: 1, text: nil, boxes: false, previous: nil) else {
            throw CancellationError()
        }
        let el = try #require(snap.elements.first)
        let verifier = MapVerifier(ax: ax, reader: reader)
        let before = verifier.facts(snap, el, text: nil)
        let waited = Locked(0)
        return verifier.judge(
            expected, before: before, target: el.node,
            now: {
                step(waited.get(), ax)
                return verifier.facts(snap, el, text: nil)
            },
            sleepMs: { waited.set(waited.get() + $0) }, halted: { false })
    }

    func page() -> FakeMapAX {
        let ax = FakeMapAX()
        ax.add(10, role: "AXLink", title: "Next")
        ax.controls = [10]
        return ax
    }

    /// The old area (3) keeps its address; at `goneAt` it leaves the window, at `newAt` area 30 arrives.
    func replace(_ ax: FakeMapAX, at t: Int, goneAt: Int, newAt: Int, url: String? = "https://example.test/2")
    {
        ax.lock.withLock {
            if t >= goneAt { ax.kids[2] = [] }
            if t >= newAt {
                ax.reads[30] = MapRead(
                    role: "AXWebArea", frame: AXRect(x: 0, y: 100, width: 1200, height: 800), url: url)
                ax.kids[2] = [30]
                ax.focusedID = 30
            }
        }
    }

    @Test func aReplacedWebAreaIsTheNewPageEvenWhenTheOldOneKeepsItsAddress() throws {
        let ax = page()
        let (outcome, effect, ms) = try run(ax) { t, ax in
            if t >= 100 { ax.setFocus(3) }  // the click moves the focus to the page first
            self.replace(ax, at: t, goneAt: 800, newAt: 1000)
        }
        #expect(outcome == .confirmed && effect == .address)
        #expect(ms >= 1000 && ms < 1300)
    }

    @Test func aNavigationSlowerThanTheOldWindowIsStillConfirmed() throws {
        let ax = page()
        // the server answers after 4 s: until then only the focus moved, then the area is replaced
        let (outcome, effect, ms) = try run(ax) { t, ax in
            if t >= 100 { ax.setFocus(3) }
            self.replace(ax, at: t, goneAt: 2500, newAt: 4000)
        }
        #expect(outcome == .confirmed && effect == .address)
        #expect(ms >= 4000)
    }

    @Test func whileTheNewPageHasNoAddressItIsPendingUpToTheDeadline() throws {
        let ax = page()
        let (outcome, _, ms) = try run(ax) { t, ax in
            self.replace(ax, at: t, goneAt: 300, newAt: 600, url: nil)
        }
        #expect(outcome == .uncertain)
        #expect(ms == MapVerifier.pageMs)
    }

    @Test func aLoadingPageIsNeverNoEffectAtEightHundredMs() throws {
        let ax = page()
        let (outcome, effect, ms) = try run(ax) { t, ax in
            ax.lock.withLock { ax.isBusy = t >= 100 && t < 2000 }
            if t >= 2000 { ax.setURL("https://example.test/2") }
        }
        #expect(outcome == .confirmed && effect == .address && ms >= 2000)
        let progress = page()
        let slow = try run(progress) { t, ax in
            ax.lock.withLock { ax.progress = t >= 100 && t < 1500 ? 0.3 : 1 }
            if t >= 1500 { ax.setURL("https://example.test/3") }
        }
        #expect(slow.0 == .confirmed && slow.2 >= 1500)
    }

    @Test func aFocusChangeAloneIsNeverThePage() throws {
        let ax = page()
        let (outcome, effect, ms) = try run(ax) { t, ax in if t >= 100 { ax.setFocus(3) } }
        #expect(outcome == .uncertain && effect == .focus)
        #expect(ms >= MapVerifier.focusQuietMs && ms < MapVerifier.pageMs)
    }

    @Test func nothingAtAllAndNoLoadingIsStillNoEffectAt800() throws {
        let ax = page()
        let (outcome, _, ms) = try run(ax) { _, _ in }
        #expect(outcome == .noEffect && ms == MapVerifier.noEffectMs)
    }

    @Test func aLoadAlreadyRunningBeforeTheClickIsNotThisClicksNavigation() throws {
        let ax = page()
        ax.isBusy = true
        let (outcome, _, ms) = try run(ax) { _, _ in }
        #expect(outcome == .noEffect && ms == MapVerifier.noEffectMs)
    }

    @Test func aWindowTitledLoadingIsPending() throws {
        #expect(MapVerifier.loadingTitle("Loading…"))
        #expect(!MapVerifier.loadingTitle("Results"))
        let ax = page()
        let (outcome, effect, ms) = try run(ax) { t, ax in
            if t >= 100 { ax.lock.withLock { ax.reads[2]?.title = t < 1800 ? "Loading…" : "Page two" } }
        }
        #expect(outcome == .confirmed && effect == .title && ms >= 1800)
    }

    @Test func aNewTabsWebAreaInTheSameWindowConfirmsAPage() throws {
        let ax = page()
        let (outcome, effect, _) = try run(ax) { t, ax in
            self.replace(ax, at: t, goneAt: 400, newAt: 400, url: "https://example.test/results")
        }
        #expect(outcome == .confirmed && effect == .address)  // same address, a new loaded web area
    }
}
