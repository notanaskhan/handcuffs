import CoreGraphics
import Testing

@testable import HCAppCore

/// F153 T5c/T5e/T5f/T5h/T5i (contract Rev 2 R4-R7): the pure click rules and placement.
@Suite struct ConfirmClickTests {
    static let human = EventOrigin(sourcePid: 0, sourceStateID: 1)

    static func press(
        _ button: ConfirmCardModel.Button = .yes, inside: Bool = true, epoch: Int? = 3,
        origin: EventOrigin? = human
    ) -> ClickGate.Press {
        ClickGate.Press(button: button, inside: inside, epoch: epoch, origin: origin)
    }

    @Test func onlyHIDSystemEventsAreHuman() {  // T5c, mutant M20
        #expect(ConfirmOrigin.isHuman(Self.human))
        for origin in [
            EventOrigin(sourcePid: 4242, sourceStateID: 1), EventOrigin(sourcePid: 0, sourceStateID: -1),
            EventOrigin(sourcePid: 0, sourceStateID: 0), EventOrigin(sourcePid: 1, sourceStateID: 0),
        ] {
            #expect(!ConfirmOrigin.isHuman(origin))
        }
        #expect(!ConfirmOrigin.isHuman(nil))
    }

    @Test func assistiveFactsAreRefused() {  // T5i
        #expect(!ConfirmAssist.refuses(Self.human))
        #expect(ConfirmAssist.refuses(EventOrigin(sourcePid: 0, sourceStateID: 1, userData: 7)))
        #expect(ConfirmAssist.refuses(EventOrigin(sourcePid: 0, sourceStateID: 1, subtype: 1)))
        #expect(ConfirmAssist.refuses(nil))
    }

    /// music-fixes (human 2026-12-22: Yes "wasn't registering"): a built-in trackpad's click is a HID-system
    /// mouse event with the touch subtype (NX_SUBTYPE_MOUSE_TOUCH = 3, IOLLEvent.h; NSEventSubtypeTouch). It is
    /// a real hand on real hardware, so it answers; tablet points and proximity (1, 2) and anything else still
    /// don't, and a touch-subtype event that a process posted still fails the origin rule.
    @Test func aTrackpadClickAnswersButTabletsAndOtherSubtypesDont() {
        let trackpad = EventOrigin(sourcePid: 0, sourceStateID: 1, subtype: 3)
        #expect(ConfirmOrigin.isHuman(trackpad) && !ConfirmAssist.refuses(trackpad))
        let up = ClickGate.Press(button: .yes, inside: true, epoch: 3, origin: trackpad)
        #expect(ClickGate.decide(down: up, up: up, armed: 3) == .yes)
        for subtype: Int64 in [1, 2, 4, -1, 99] {
            #expect(ConfirmAssist.refuses(EventOrigin(sourcePid: 0, sourceStateID: 1, subtype: subtype)))
        }
        let posted = EventOrigin(sourcePid: 4242, sourceStateID: 1, subtype: 3)
        let fake = ClickGate.Press(button: .yes, inside: true, epoch: 3, origin: posted)
        #expect(ClickGate.decide(down: fake, up: fake, armed: 3) == nil)
    }

    @Test func aRealArmedClickOnOneButtonAnswers() {
        #expect(ClickGate.decide(down: Self.press(), up: Self.press(), armed: 3) == .yes)
    }

    @Test func downBeforeArmingThenUpAfterIsNoAnswer() {  // T5e, mutant M42
        #expect(ClickGate.decide(down: Self.press(epoch: nil), up: Self.press(), armed: 3) == nil)
        // a hide between
        #expect(ClickGate.decide(down: Self.press(epoch: 2), up: Self.press(), armed: 3) == nil)
        #expect(ClickGate.decide(down: nil, up: Self.press(), armed: 3) == nil)
        #expect(ClickGate.decide(down: Self.press(), up: Self.press(), armed: nil) == nil)
    }

    @Test func upOutsideOrOnAnotherButtonIsNoAnswer() {  // T5f, mutant M43
        #expect(ClickGate.decide(down: Self.press(), up: Self.press(inside: false), armed: 3) == nil)
        #expect(ClickGate.decide(down: Self.press(.yes), up: Self.press(.no), armed: 3) == nil)
    }

    @Test func eitherEventFailingTheOriginIsNoAnswer() {  // mutant M21
        let posted = EventOrigin(sourcePid: 4242, sourceStateID: 1)
        #expect(ClickGate.decide(down: Self.press(origin: posted), up: Self.press(), armed: 3) == nil)
        #expect(ClickGate.decide(down: Self.press(), up: Self.press(origin: posted), armed: 3) == nil)
        #expect(ClickGate.decide(down: Self.press(), up: Self.press(origin: nil), armed: 3) == nil)
        let assisted = EventOrigin(sourcePid: 0, sourceStateID: 1, userData: 1)
        #expect(ClickGate.decide(down: Self.press(), up: Self.press(origin: assisted), armed: 3) == nil)
    }

    /// T5h, mutant M45: the screen under the pointer, else main, else the first; top right, inside.
    @Test func placementFollowsThePointer() throws {
        let one = CardPlacement.Screen(
            frame: CGRect(x: 0, y: 0, width: 1000, height: 800),
            visible: CGRect(x: 0, y: 0, width: 1000, height: 775))
        let two = CardPlacement.Screen(
            frame: CGRect(x: 1000, y: 0, width: 1200, height: 900),
            visible: CGRect(x: 1000, y: 0, width: 1200, height: 875))
        let size = CGSize(width: 440, height: 420)
        let onTwo = try #require(
            CardPlacement.frame(pointer: CGPoint(x: 1500, y: 300), screens: [one, two], main: 0, size: size))
        #expect(two.visible.contains(onTwo) && onTwo.maxX == two.visible.maxX - 12 && onTwo.maxY == 875 - 12)
        let gap = try #require(
            CardPlacement.frame(pointer: CGPoint(x: -50, y: -50), screens: [one, two], main: 1, size: size))
        #expect(two.visible.contains(gap))
        let noMain = try #require(
            CardPlacement.frame(pointer: CGPoint(x: -50, y: -50), screens: [one, two], main: nil, size: size))
        #expect(one.visible.contains(noMain))
        #expect(CardPlacement.frame(pointer: .zero, screens: [], main: nil, size: size) == nil)
    }

    @Test func aDoubleClickIsNoAnswer() {  // security review LOW
        let double = ClickGate.Press(button: .yes, inside: true, epoch: 3, origin: Self.human, clickCount: 2)
        #expect(ClickGate.decide(down: double, up: Self.press(), armed: 3) == nil)
        #expect(ClickGate.decide(down: Self.press(), up: Self.press(), armed: 3) == .yes)
    }
}
