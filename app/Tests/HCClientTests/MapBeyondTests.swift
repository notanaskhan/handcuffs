import Foundation
import HCAccess
import HCProtocol
import Testing

@testable import HCClient

/// v1.27 (release 1 check): pass B beyond finds a named control below the fold so the brain can scroll to it;
/// the result says what is visible.
@Suite struct MapBeyondTests {
    func scene() -> FakeMapAX {
        let ax = FakeMapAX()
        ax.add(10, role: "AXLink", title: "View history")
        ax.add(11, role: "AXLink", title: "Next", frame: AXRect(x: 100, y: 1500, width: 60, height: 20))
        ax.add(12, role: "AXTextField", title: "Note", frame: AXRect(x: 100, y: 1600, width: 200, height: 20))
        ax.controls = [10]
        ax.beyond["Next"] = [11, 12]
        return ax
    }

    func built(_ ax: FakeMapAX, beyond: Bool) -> MapSnapshot? {
        let got = mapReader(ax).build(
            pid: 42, text: "Next", boxes: false, beyond: beyond, previous: nil)
        if case .map(let s) = got { return s }
        return nil
    }

    @Test func beyondFindsANamedLinkBelowTheFoldButNeverAField() throws {
        let snap = try #require(built(scene(), beyond: true))
        #expect(snap.elements.map(\.label) == ["View history", "Next"])
        #expect(snap.beyond)
        let next = try #require(snap.elements.last)
        #expect(next.frame.y > (snap.visible?.y ?? 0) + (snap.visible?.height ?? 0))
    }

    @Test func withoutBeyondOnlyTheVisiblePartIsSearched() throws {
        let snap = try #require(built(scene(), beyond: false))
        #expect(snap.elements.map(\.label) == ["View history"])
    }

    @Test func theViewIsTheWebAreaClippedToTheWindow() {
        let view = MapService.view(AXRect(x: 0, y: 100.4, width: 1200, height: 800))
        #expect(view == MapViewBody(x: 0, y: 100, w: 1200, h: 800))
    }
}
