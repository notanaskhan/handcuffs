import Foundation
import HCStop
import HCStopTestSupport
import Testing

private let esc = KeyDown(keycode: 53, autorepeat: false)
private let escRepeat = KeyDown(keycode: 53, autorepeat: true)
private let keyA = KeyDown(keycode: 0, autorepeat: false)

/// Feeds keys at absolute times; returns how many stops fired.
private func stops(_ keys: [(TimeInterval, KeyDown)]) -> Int {
    let clock = ManualClock(0)
    var detector = DoubleEscDetector(clock: clock.source)
    var fired = 0
    for (time, key) in keys {
        clock.set(time)
        if detector.observe(key) { fired += 1 }
    }
    return fired
}

/// Double-Esc within 1 s (contract: detector cases, Rev 2 item 9).
extension HCStopTests {
    @Test func escTwiceNineTenthsApartStops() {
        #expect(stops([(0, esc), (0.9, esc)]) == 1)
    }

    @Test func escTwiceElevenTenthsApartDoesNotStop() {
        #expect(stops([(0, esc), (1.1, esc)]) == 0)
    }

    @Test func escAtExactlyOneSecondStops() {
        #expect(DoubleEscDetector.window == 1.0)
        #expect(stops([(0, esc), (1.0, esc)]) == 1)
    }

    @Test func threeEscsWithinOneSecondStopOnce() {
        #expect(stops([(0, esc), (0.3, esc), (0.6, esc)]) == 1)
    }

    @Test func fourEscsWithinOneSecondStopTwiceAtMost() {
        // The window resets after a stop: the third Esc opens a fresh window.
        #expect(stops([(0, esc), (0.2, esc), (0.4, esc), (0.6, esc)]) == 2)
    }

    @Test func autoRepeatEscNeverStops() {
        #expect(stops([(0, esc), (0.1, escRepeat), (0.2, escRepeat), (0.3, escRepeat)]) == 0)
        #expect(stops([(0, escRepeat), (0.5, escRepeat)]) == 0)
    }

    @Test func otherKeysBetweenEscsDoNotResetTheWindow() {
        #expect(stops([(0, esc), (0.3, keyA), (0.6, esc)]) == 1)
    }

    @Test func otherKeysAloneNeverStop() {
        #expect(stops([(0, keyA), (0.1, keyA)]) == 0)
    }

    @Test func aLateEscOpensANewWindow() {
        #expect(stops([(0, esc), (1.5, esc), (2.2, esc)]) == 1)
    }

    @Test func escKeycodeIs53() {
        #expect(DoubleEscDetector.escKeycode == 53)
    }

    @Test func controllerStopsOnDoubleEscThroughTheTap() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.escs(at: [0, 0.9])
        #expect(rig.controller.latch.isStopped)
        #expect(rig.waitForStops(1) == 1)
        #expect(rig.stops.values == [.doubleEsc])
    }

    @Test func controllerDoesNotStopOnSlowEscs() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.escs(at: [0, 1.1])
        rig.tap.key(53, autorepeat: true)
        #expect(!rig.controller.latch.isStopped)
        #expect(rig.waitForStops(0) == 0)
    }

    @Test func controllerStopsOnEscAEsc() throws {
        let rig = Rig()
        try rig.controller.start()
        rig.tap.key()
        rig.clock.advance(0.4)
        rig.tap.key(0)
        rig.clock.advance(0.4)
        rig.tap.key()
        #expect(rig.controller.latch.isStopped)
    }
}
