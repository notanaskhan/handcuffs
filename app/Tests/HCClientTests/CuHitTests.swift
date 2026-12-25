import HCAccess
import Testing

@testable import HCClient

/// 2026-12-25: an app whose hit-test answers with its menu bar: the element is found by geometry.
@Suite struct CuHitTests {
    struct Tree {
        var reads: [Int: CuHit.Read] = [:]
        func read(_ n: AXNode) -> CuHit.Read? { reads.first { axn($0.key) == n }?.value }
    }

    static func rect(_ x: Double, _ y: Double, _ w: Double, _ h: Double) -> AXRect {
        AXRect(x: x, y: y, width: w, height: h)
    }

    // app 0 > [menubar 1, window 2 > page 3 > [content 4, header 5 > button 6]]
    let tree = Tree(reads: [
        0: .init(role: "AXApplication", frame: nil, children: [axn(1), axn(2)]),
        1: .init(role: "AXMenuBar", frame: rect(0, 0, 1800, 39), children: []),
        2: .init(role: "AXWindow", frame: rect(300, 100, 1200, 850), children: [axn(3)]),
        3: .init(role: "AXGroup", frame: rect(300, 113, 1200, 840), children: [axn(4), axn(5)]),
        4: .init(role: "AXGroup", frame: rect(492, 113, 1008, 840), children: []),
        5: .init(role: "AXGroup", frame: rect(300, 113, 1200, 50), children: [axn(6)]),
        6: .init(role: "AXButton", frame: rect(1398, 121, 94, 28), children: []),
    ])

    @Test func aHitOutsideThePointIsReplacedByTheSmallestElementThere() {
        let got = CuHit.element(
            hit: axn(1), app: axn(0), x: 1445, y: 135, read: tree.read, actions: { _ in [] })
        #expect(got == axn(6))
    }

    @Test func aHitThatIsTheSmallestThereIsKept() {
        let got = CuHit.element(
            hit: axn(4), app: axn(0), x: 900, y: 500, read: tree.read, actions: { _ in [] })
        #expect(got == axn(4))
        let button = CuHit.element(
            hit: axn(6), app: axn(0), x: 1445, y: 135, read: tree.read, actions: { _ in [] })
        #expect(button == axn(6))
    }

    /// Live with the app in front: the answer was a page-sized unlabelled group over the header.
    @Test func aPlainContainerAnswerGivesWayToTheSmallerElementAtThePoint() {
        let got = CuHit.element(
            hit: axn(4), app: axn(0), x: 1445, y: 135, read: tree.read, actions: { _ in [] })
        #expect(got == axn(6))
    }

    @Test func aClickableContainerIsNeverLookedPast() {
        let got = CuHit.element(
            hit: axn(4), app: axn(0), x: 1445, y: 135, read: tree.read, actions: { _ in ["AXPress"] })
        #expect(got == axn(4))
        let unreadable = CuHit.element(
            hit: axn(4), app: axn(0), x: 1445, y: 135, read: tree.read, actions: { _ in nil })
        #expect(unreadable == axn(4))  // actions unreadable: kept (fails safe)
    }

    @Test func noWindowAtThePointKeepsTheHit() {
        #expect(
            CuHit.element(hit: axn(1), app: axn(0), x: 10, y: 10, read: tree.read, actions: { _ in [] })
                == axn(1))
        #expect(
            CuHit.element(hit: nil, app: axn(0), x: 5000, y: 5000, read: tree.read, actions: { _ in [] })
                == nil)
    }

    // security review 2026-12-25: geometry never guesses under a clickable overlay, never from no answer, and
    // looks only in the frontmost window

    @Test func noAnswerIsNeverReplacedByGeometry() {
        #expect(
            CuHit.element(hit: nil, app: axn(0), x: 1445, y: 135, read: tree.read, actions: { _ in [] })
                == nil)
    }

    @Test func theGranolaLikeSiblingContainerStillGivesWayToTheButton() {
        // only the button itself lists AXPress: the pick and the clickable element agree
        let got = CuHit.element(
            hit: axn(4), app: axn(0), x: 1445, y: 135, read: tree.read,
            actions: { $0 == axn(6) ? ["AXPress"] : [] })
        #expect(got == axn(6))
    }

    @Test func aClickableOverlayAtThePointKeepsTheAnswer() {
        // a transparent overlay with its own click handler over the header, bigger than the button
        var overlaid = tree
        overlaid.reads[3] = .init(
            role: "AXGroup", frame: Self.rect(300, 113, 1200, 840), children: [axn(4), axn(5), axn(7)])
        overlaid.reads[7] = .init(role: "AXGroup", frame: Self.rect(1300, 113, 200, 60), children: [])
        let got = CuHit.element(
            hit: axn(4), app: axn(0), x: 1445, y: 135, read: overlaid.read,
            actions: { $0 == axn(7) || $0 == axn(6) ? ["AXPress"] : [] })
        #expect(got == axn(4))
    }

    @Test func onlyTheFrontmostWindowIsSearched() {
        // a second window behind, listed first, with a smaller element at the same point
        var two = tree
        two.reads[0] = .init(role: "AXApplication", frame: nil, children: [axn(1), axn(8), axn(2)])
        two.reads[8] = .init(role: "AXWindow", frame: Self.rect(1300, 100, 400, 400), children: [axn(9)])
        two.reads[9] = .init(role: "AXButton", frame: Self.rect(1440, 130, 10, 10), children: [])
        let front = CuHit.element(
            hit: axn(4), app: axn(0), x: 1445, y: 135, front: axn(2), read: two.read, actions: { _ in [] })
        #expect(front == axn(6))
        let listed = CuHit.element(
            hit: axn(4), app: axn(0), x: 1445, y: 135, read: two.read, actions: { _ in [] })
        #expect(listed == axn(9))  // unreadable front window: the first the app lists (front to back)
    }
}
