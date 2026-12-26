import Foundation
import HCAccess
import HCInput
import HCInputTestSupport
import HCProtocol
import Testing

@testable import HCClient

/// Release 3 (protocol v1.29): hover, drag, sliders, plain named hits and embedded frames on the live map,
/// on fakes (no screen, no real input).
@Suite struct MapMotionTests {
    /// The rig's page plus a trigger text, a menu item that shows on hover, two list items and a bin.
    static func rig() -> MapRig {
        let rig = MapRig()
        let ax = rig.ax
        ax.add(
            20, role: "AXStaticText", frame: AXRect(x: 300, y: 120, width: 60, height: 18), value: "Products")
        ax.add(30, role: "AXStaticText", frame: AXRect(x: 600, y: 300, width: 80, height: 20), value: "Alpha")
        ax.add(31, role: "AXStaticText", frame: AXRect(x: 600, y: 400, width: 80, height: 20), value: "Delta")
        ax.add(32, role: "AXGroup", description: "Bin", frame: AXRect(x: 900, y: 600, width: 200, height: 50))
        ax.named = ["Products": [20], "Alpha": [30], "Delta": [31], "Bin": [32]]
        let ids = [10, 11, 12, 13, 20, 30, 31, 32, 40]
        ax.hit = { x, y in ids.first { ax.frame($0)?.contains(x, y) == true } }
        return rig
    }

    static func build(_ rig: MapRig, _ text: String, also: String? = nil) {
        rig.version =
            rig.store.build(
                pid: CuRig.pid, text: text, boxes: false, extra: MapExtra(plain: true, also: also))?.version
            ?? 0
    }

    @Test func plainNamedHitsJoinTheMapWithoutAPressAction() throws {
        let rig = Self.rig()
        Self.build(rig, "Products")
        let snap = try #require(rig.store.current(CuRig.pid))
        let trigger = try #require(snap.elements.first { $0.label == "Products" })
        #expect(trigger.role == "AXStaticText" && !trigger.canPress && !trigger.body.press)
        // without `plain` the same search keeps no plain text (R1 maps are unchanged)
        let plain = rig.store.build(pid: CuRig.pid, text: "Products", boxes: false)
        #expect(plain?.elements.contains { $0.label == "Products" } == false)
        // the text of a pressable control is that control's own: never a second element
        rig.ax.add(41, role: "AXStaticText", value: "Continue", parent: 11)
        rig.ax.acts[11] = ["AXPress"]
        rig.ax.named["Continue"] = [41]
        Self.build(rig, "Continue")
        let after = try #require(rig.store.current(CuRig.pid))
        #expect(after.elements.filter { $0.label == "Continue" }.map(\.role) == ["AXButton"])
    }

    @Test func aHoverMovesThePointerWithNoButtonAndConfirmsTheMenu() throws {
        let rig = Self.rig()
        Self.build(rig, "Products")
        let ax = rig.ax
        rig.cu.sink.afterMotion = { _ in  // the menu opens under the pointer
            ax.add(
                40, role: "AXLink", title: "Pricing", frame: AXRect(x: 300, y: 150, width: 100, height: 30))
            ax.lock.withLock { ax.controls = [10, 11, 12, 13, 40] }
        }
        let done = try rig.act("hover", "Products", role: "AXStaticText", expected: "menu")
        #expect(
            done.status == .done && done.outcome?.outcome == .confirmed && done.outcome?.effectSeen == .dialog
        )
        #expect(rig.cu.sink.events.isEmpty)  // no button, no key
        #expect(rig.cu.sink.motions.map(\.kind) == [.move])
        #expect(rig.cu.sink.motions.first?.location == InputPoint(x: 330, y: 129))
    }

    @Test func aDragPressesMovesAndReleasesOnTheDropTarget() throws {
        let rig = Self.rig()
        Self.build(rig, "Alpha", also: "Delta")
        let ax = rig.ax
        rig.cu.sink.afterPost = { event in
            if !event.down { ax.setFrame(30, AXRect(x: 600, y: 420, width: 80, height: 20)) }  // reordered
        }
        let done = try rig.act(
            "drag", "Alpha", role: "AXStaticText", expected: "any",
            drop: (rig.id("Delta"), "AXStaticText", "Delta"))
        #expect(done.status == .done && done.outcome?.outcome == .confirmed)
        #expect(done.outcome?.routeUsed == .drag && done.outcome?.effectSeen == .layout)
        let events = rig.cu.sink.events
        #expect(events.map(\.down) == [true, false])
        #expect(events.first?.location == InputPoint(x: 640, y: 310))
        #expect(events.last?.location == InputPoint(x: 640, y: 410))  // released on Delta, not where it began
        let drags = rig.cu.sink.motions.filter { $0.kind == .drag }
        #expect(drags.count == MapActor.dragSteps + 1 && drags.last?.location == InputPoint(x: 640, y: 410))
        #expect(rig.cu.ledger.held.isEmpty)
    }

    @Test func aDropTargetThatChangedMidDragGoesBackAndIsStale() throws {
        let rig = Self.rig()
        Self.build(rig, "Alpha", also: "Bin")
        let ax = rig.ax
        let drags = Locked(0)
        rig.cu.sink.afterMotion = { m in
            guard m.kind == .drag else { return }
            drags.set(drags.get() + 1)
            if drags.get() == 5 { ax.lock.withLock { ax.reads[32]?.description = "Delete forever" } }
        }
        let done = try rig.act(
            "drag", "Alpha", role: "AXStaticText", expected: "any", drop: (rig.id("Bin"), "AXGroup", "Bin"))
        #expect(done.status == .refused && done.reason == .stale)
        #expect(rig.cu.sink.events.last.map { !$0.down && $0.location == InputPoint(x: 640, y: 310) } == true)
        #expect(rig.cu.ledger.held.isEmpty)
    }

    // review HIGH 1: the judged drop target must still be what answers at the drop point before the release
    @Test func aZoneMovedUnderTheDropPointMidDragIsNeverDroppedOn() throws {
        let rig = Self.rig()
        Self.build(rig, "Alpha", also: "Delta")
        let ax = rig.ax
        let drags = Locked(0)
        rig.cu.sink.afterMotion = { m in
            guard m.kind == .drag else { return }
            drags.set(drags.get() + 1)
            if drags.get() == 5 {
                ax.add(
                    50, role: "AXGroup", description: "Delete forever",
                    frame: AXRect(x: 560, y: 380, width: 200, height: 80))
                ax.hit = { x, y in AXRect(x: 560, y: 380, width: 200, height: 80).contains(x, y) ? 50 : nil }
            }
        }
        let done = try rig.act(
            "drag", "Alpha", role: "AXStaticText", expected: "any",
            drop: (rig.id("Delta"), "AXStaticText", "Delta"))
        #expect(done.status == .refused && done.reason == .stale)
        #expect(rig.cu.sink.events.last.map { !$0.down && $0.location == InputPoint(x: 640, y: 310) } == true)
        #expect(rig.cu.sink.motions.last?.location == InputPoint(x: 640, y: 310))  // moved back first
        #expect(rig.cu.ledger.held.isEmpty)
    }

    // review MEDIUM: a halt mid-drag moves back to the start before the release there
    @Test func theUsersInputMidDragGoesBackBeforeTheRelease() throws {
        let rig = Self.rig()
        Self.build(rig, "Alpha", also: "Delta")
        let cu = rig.cu
        let drags = Locked(0)
        rig.cu.sink.afterMotion = { m in
            guard m.kind == .drag else { return }
            drags.set(drags.get() + 1)
            if drags.get() == 6 { cu.userActive = true }
        }
        let done = try rig.act(
            "drag", "Alpha", role: "AXStaticText", expected: "any",
            drop: (rig.id("Delta"), "AXStaticText", "Delta"))
        #expect(done.reason == .userActive)
        #expect(rig.cu.sink.motions.last?.location == InputPoint(x: 640, y: 310))
        #expect(rig.cu.sink.events.last.map { !$0.down && $0.location == InputPoint(x: 640, y: 310) } == true)
        #expect(rig.cu.ledger.held.isEmpty)
    }

    @Test func aDragWithoutADropOrOntoAnotherAppIsRefused() throws {
        let rig = Self.rig()
        Self.build(rig, "Alpha", also: "Bin")
        let none = try rig.act("drag", "Alpha", role: "AXStaticText", expected: "any")
        #expect(none.status == .refused && none.reason == .unsupported)
        rig.cu.under = CuApp(pid: 7, bundleID: "com.other", name: "Other")
        let other = try rig.act(
            "drag", "Alpha", role: "AXStaticText", expected: "any", drop: (rig.id("Bin"), "AXGroup", "Bin"))
        #expect(other.reason == .covered)
        #expect(rig.cu.sink.events.isEmpty)
    }

    /// A 0...100 slider at 50 that takes focus when clicked and moves `step` per arrow key.
    static func slider(_ rig: MapRig, step: Double = 1, keys: Bool = true) {
        let ax = rig.ax
        ax.add(15, role: "AXSlider", title: "Volume", frame: AXRect(x: 400, y: 700, width: 116, height: 16))
        ax.setValue(15, "50")
        ax.setAttr(15, "AXMinValue", "0")
        ax.setAttr(15, "AXMaxValue", "100")
        ax.controls = [10, 11, 12, 13, 15]
        let ids = [10, 11, 12, 13, 15]
        ax.hit = { x, y in ids.first { ax.frame($0)?.contains(x, y) == true } }
        rig.cu.sink.afterPost = { event in
            if case .button = event.input, !event.down { ax.setFocus(15) }
            guard keys, event.down, case .key(let code) = event.input else { return }
            let now = Double(ax.lock.withLock { ax.values[15] } ?? "0") ?? 0
            let next: Double =
                switch code {
                case 124: min(100, now + step)
                case 123: max(0, now - step)
                case 115: 0
                case 119: 100
                default: now
                }
            ax.setValue(15, String(Int(next)))
        }
        rig.version = rig.store.build(pid: CuRig.pid, text: nil, boxes: false)?.version ?? 0
    }

    @Test func aSliderIsFocusedOnItsThumbThenSetWithArrowKeys() throws {
        let rig = MapRig()
        Self.slider(rig, step: 5)
        let done = try rig.act("slide", "Volume", role: "AXSlider", expected: "control", text: "30%")
        #expect(
            done.status == .done && done.outcome?.outcome == .confirmed && done.outcome?.routeUsed == .keys)
        #expect(rig.ax.lock.withLock { rig.ax.values[15] } == "30")
        // the focusing click lands on the thumb where the value is (50 %), so it changes nothing by itself
        #expect(rig.cu.sink.events.first?.location == InputPoint(x: 458, y: 708))
        let ends = try rig.act("slide", "Volume", role: "AXSlider", expected: "control", text: "max")
        #expect(ends.outcome?.outcome == .confirmed && rig.ax.lock.withLock { rig.ax.values[15] } == "100")
        let already = try rig.act("slide", "Volume", role: "AXSlider", expected: "control", text: "100")
        #expect(already.outcome?.outcome == .confirmed && already.outcome?.effectSeen == MapEffect.none)
    }

    @Test func aSliderThatIgnoresKeysIsDraggedAndAnUnknownValueRefused() throws {
        let rig = MapRig()
        Self.slider(rig, keys: false)
        let ax = rig.ax
        rig.cu.sink.afterMotion = { m in  // the thumb follows a held drag
            guard m.kind == .drag else { return }
            ax.setValue(15, String(Int(((m.location.x - 408) / 100 * 100).rounded())))
        }
        let done = try rig.act("slide", "Volume", role: "AXSlider", expected: "control", text: "20")
        #expect(done.outcome?.outcome == .confirmed && done.outcome?.routeUsed == .drag)
        #expect(rig.cu.sink.events.last.map { !$0.down && $0.location?.x == 428 } == true)
        #expect(rig.cu.ledger.held.isEmpty)
        let bad = try rig.act("slide", "Volume", role: "AXSlider", expected: "control", text: "loud")
        #expect(bad.status == .failed && bad.reason == .unsupported)
    }

    // review MEDIUM: the slider must still answer where its thumb's button comes up
    @Test func aThumbDragWhoseReleasePointIsCoveredGoesBack() throws {
        let rig = MapRig()
        Self.slider(rig, keys: false)
        let ax = rig.ax
        rig.cu.sink.afterMotion = { m in
            if m.kind == .drag { ax.hit = { _, _ in nil } }  // an overlay took the track mid-drag
        }
        let done = try rig.act("slide", "Volume", role: "AXSlider", expected: "control", text: "20")
        #expect(done.reason == .stale)
        #expect(rig.cu.sink.events.last.map { !$0.down && $0.location?.x == 458 } == true)
        #expect(rig.cu.ledger.held.isEmpty)
    }

    @Test func elementsInsideAnEmbeddedFrameAreMarked() throws {
        let rig = MapRig()
        let ax = rig.ax
        ax.add(50, role: "AXGroup", frame: AXRect(x: 100, y: 700, width: 300, height: 80))
        ax.add(51, role: "AXWebArea", frame: AXRect(x: 100, y: 700, width: 300, height: 80), parent: 50)
        ax.add(
            52, role: "AXButton", title: "Frame button", frame: AXRect(x: 110, y: 720, width: 90, height: 20),
            parent: 51)
        ax.frames = [51]
        ax.controls = [10, 11, 52]
        let snap = try #require(rig.store.build(pid: CuRig.pid, text: nil, boxes: false))
        #expect(snap.elements.first { $0.label == "Frame button" }?.inFrame == true)
        #expect(snap.elements.first { $0.label == "Continue" }?.inFrame == false)
        #expect(snap.elements.first { $0.label == "Frame button" }?.body.inFrame == true)
    }
}
