import Foundation
import HCAccess
import HCInput
import HCInputTestSupport
import HCProtocol
import Testing

@testable import HCClient

/// Forms on the live map (protocol v1.28 `choose` / `set`, docs/engine/plan.md § 5 R2.3) on fakes.
@Suite struct MapFormsTests {
    /// A rig with extra form nodes (ids >= 20); the hit test answers the smallest node under the point.
    func rig(_ add: (FakeMapAX) -> Void, controls: [Int]) -> MapRig {
        let rig = MapRig()
        add(rig.ax)
        rig.ax.controls = [10, 11, 12, 13] + controls
        let ax = rig.ax
        ax.hit = { x, y in
            let ids = ax.lock.withLock { Array(ax.reads.keys) }.filter { $0 >= 10 }
            return ids.filter { ax.frame($0)?.contains(x, y) == true }
                .min { (ax.frame($0)?.area ?? 0) < (ax.frame($1)?.area ?? 0) }
        }
        rig.version = rig.store.build(pid: CuRig.pid, text: nil, boxes: false)?.version ?? 0
        return rig
    }

    func ups(_ rig: MapRig) -> [InputPoint] {
        rig.cu.sink.events.filter { $0.input == .button(.left) && !$0.down }.compactMap(\.location)
    }

    @Test func aCheckboxIsPressedOnlyWhenItsStateDiffersThenItsStateIsRead() throws {
        let off = rig(
            { ax in
                ax.add(
                    20, role: "AXCheckBox", title: "I agree",
                    frame: AXRect(x: 100, y: 600, width: 14, height: 14),
                    value: "0")
            }, controls: [20])
        let ax = off.ax
        off.cu.sink.afterPost = { e in if e.input == .button(.left), !e.down { ax.setValue(20, "1") } }
        let done = try off.act("set", "I agree", role: "AXCheckBox", expected: "control", text: "on")
        #expect(done.outcome?.outcome == .confirmed && done.outcome?.effectSeen == .control)
        #expect(ups(off).count == 1)
        // already on: nothing is pressed
        let again = try off.act("set", "I agree", role: "AXCheckBox", expected: "control", text: "on")
        #expect(again.outcome?.outcome == .confirmed && again.outcome?.effectSeen == MapEffect.none)
        #expect(ups(off).count == 1)
        // a radio is never "unticked" by pressing it; an unknown state value is never guessed
        let radio = rig(
            { ax in
                ax.add(21, role: "AXRadioButton", title: "Return trip", value: "1")
                ax.add(22, role: "AXCheckBox", title: "Mixed", value: "2")
            }, controls: [21, 22])
        let unset = try radio.act(
            "set", "Return trip", role: "AXRadioButton", expected: "control", text: "off")
        #expect(unset.reason == .unsupported && radio.cu.sink.events.isEmpty)
        let mixed = try radio.act("set", "Mixed", role: "AXCheckBox", expected: "control", text: "on")
        #expect(mixed.reason == .unsupported && radio.cu.sink.events.isEmpty)
    }

    @Test func aDeadCheckboxIsNoEffect() throws {
        let r = rig(
            {
                $0.add(
                    20, role: "AXCheckBox", title: "Terms",
                    frame: AXRect(x: 100, y: 600, width: 14, height: 14),
                    value: "0")
            }, controls: [20])
        let done = try r.act("set", "Terms", role: "AXCheckBox", expected: "control", text: "on")
        #expect(done.outcome?.outcome == .noEffect && ups(r).count == 1)
    }

    @Test func aNativeSelectOpensItsMenuAndTheNamedItemIsPressedThenTheValueRead() throws {
        let r = rig(
            { ax in
                ax.add(
                    20, role: "AXPopUpButton", title: "Cabin",
                    frame: AXRect(x: 100, y: 600, width: 130, height: 20),
                    value: "Economy")
            }, controls: [20])
        let ax = r.ax
        let items = [("Economy", 31), ("Premium economy", 32), ("Business", 33)]
        r.cu.sink.afterPost = { e in
            guard e.input == .button(.left), !e.down, let p = e.location else { return }
            // the click opens the native menu (outside the page)
            if ax.frame(20)?.contains(p.x, p.y) == true {
                ax.add(30, role: "AXMenu", frame: AXRect(x: 90, y: 595, width: 160, height: 80), parent: 2)
                for (n, (title, id)) in items.enumerated() {
                    ax.add(
                        id, role: "AXMenuItem", title: title,
                        frame: AXRect(x: 90, y: 600 + Double(24 * n), width: 160, height: 24), parent: 30)
                }
            } else if ax.frame(33)?.contains(p.x, p.y) == true {
                ax.setValue(20, "Business")
            }
        }
        let done = try r.act("choose", "Cabin", role: "AXPopUpButton", expected: "control", text: "business")
        #expect(
            done.status == .done && done.outcome?.outcome == .confirmed
                && done.outcome?.effectSeen == .control)
        let clicks = ups(r)
        #expect(clicks.count == 2 && ax.frame(33)?.contains(clicks[1].x, clicks[1].y) == true)
        // already Business: no click at all
        let again = try r.act("choose", "Cabin", role: "AXPopUpButton", expected: "control", text: "Business")
        #expect(again.outcome?.outcome == .confirmed && again.outcome?.effectSeen == MapEffect.none)
        #expect(ups(r).count == 2)
    }

    @Test func anExactItemScrolledOutOfALongMenuIsTypedOnTheSelect() throws {
        let r = rig(
            { ax in
                ax.add(
                    20, role: "AXPopUpButton", title: "Year",
                    frame: AXRect(x: 100, y: 600, width: 80, height: 20),
                    value: "Year")
            }, controls: [20])
        let ax = r.ax
        let typed = Locked<String>("")
        r.cu.sink.afterPost = { e in
            if e.input == .button(.left), !e.down {
                ax.setFocus(20)
                ax.add(30, role: "AXMenu", frame: AXRect(x: 90, y: 595, width: 160, height: 100), parent: 2)
                ax.add(
                    31, role: "AXMenuItem", title: "1990",  // below the rows the menu shows
                    frame: AXRect(x: 90, y: 1400, width: 160, height: 24), parent: 30)
            }
            if e.down, !e.text.isEmpty {
                typed.set(typed.get() + String(decoding: e.text, as: UTF16.self))
                if typed.get() == "1990" { ax.setValue(20, "1990") }
            }
        }
        let done = try r.act("choose", "Year", role: "AXPopUpButton", expected: "control", text: "1990")
        #expect(done.outcome?.outcome == .confirmed && typed.get() == "1990" && ups(r).count == 1)
    }

    @Test func aDropdownWithoutTheValueIsClosedAndNoEffect() throws {
        let r = rig(
            { ax in
                ax.add(
                    20, role: "AXPopUpButton", title: "Seat",
                    frame: AXRect(x: 100, y: 600, width: 130, height: 20))
            }, controls: [20])
        let done = try r.act("choose", "Seat", role: "AXPopUpButton", expected: "control", text: "Window")
        #expect(done.outcome?.outcome == .noEffect && ups(r).count == 1)
        #expect(r.cu.sink.events.contains { $0.down && $0.input != .button(.left) })  // Escape closed it
    }

    @Test func aSuggestionFieldIsTypedKeyByKeyAndTheMatchingSuggestionPressedNeverReturn() throws {
        let r = rig(
            { ax in
                ax.add(
                    20, role: "AXComboBox", title: "From",
                    frame: AXRect(x: 100, y: 700, width: 150, height: 22),
                    value: "")
            }, controls: [20])
        let ax = r.ax
        let typed = Locked<[UInt16]>([])
        r.cu.sink.afterPost = { e in
            if e.input == .button(.left), !e.down, let p = e.location {
                if ax.frame(20)?.contains(p.x, p.y) == true { ax.setFocus(20) }
                if ax.frame(41)?.contains(p.x, p.y) == true { ax.setValue(20, "Dubai World Central (DWC)") }
            }
            if e.down, !e.text.isEmpty {
                typed.set(typed.get() + e.text)
                ax.setValue(20, String(decoding: typed.get(), as: UTF16.self))
                if typed.get().count == 5 {  // the list shows once the whole word is in
                    ax.add(40, role: "AXList", frame: AXRect(x: 100, y: 725, width: 220, height: 60))
                    ax.add(
                        41, role: "AXStaticText", frame: AXRect(x: 100, y: 726, width: 220, height: 28),
                        value: "Dubai World Central (DWC)", parent: 40, actions: ["AXPress"])
                    ax.add(
                        42, role: "AXStaticText", frame: AXRect(x: 100, y: 755, width: 220, height: 28),
                        value: "Dublin (DUB)", parent: 40, actions: ["AXPress"])
                    ax.lock.withLock { ax.named["Dubai"] = [20, 41] }
                }
            }
        }
        let done = try r.act("choose", "From", role: "AXComboBox", expected: "control", text: "Dubai")
        // security review HIGH: a web suggestion is never pressed here; it is left showing for the gate
        #expect(done.outcome?.outcome == .uncertain && done.outcome?.effectSeen == .dialog)
        let chars = r.cu.sink.events.filter { $0.down && !$0.text.isEmpty }
        #expect(chars.count == 5)  // one character per event
        // never Return to accept
        #expect(!r.cu.sink.events.contains { $0.down && $0.text.isEmpty && $0.input == .key(36) })
        #expect(ups(r).count == 1)  // only the field's own focusing click
    }

    @Test func aButtonBesideTheFieldIsNeverAnOptionAndANativeNearMatchIsNotPressed() throws {
        let r = rig(
            { ax in
                ax.add(
                    20, role: "AXComboBox", title: "To",
                    frame: AXRect(x: 100, y: 700, width: 150, height: 22),
                    value: "")
                ax.add(
                    41, role: "AXButton", title: "Alice – send now",
                    frame: AXRect(x: 100, y: 726, width: 220, height: 28), actions: ["AXPress"])
                ax.lock.withLock { ax.named["Alice"] = [41] }
            }, controls: [20])
        let ax = r.ax
        r.cu.sink.afterPost = { e in
            if e.input == .button(.left), !e.down { ax.setFocus(20) }
            if e.down, !e.text.isEmpty { ax.setValue(20, "Alice") }
        }
        let done = try r.act("choose", "To", role: "AXComboBox", expected: "control", text: "Alice")
        #expect(done.outcome?.effectSeen == .text && ups(r).count == 1)  // typed; the button never pressed
        let native = rig(
            { ax in
                ax.add(
                    20, role: "AXPopUpButton", title: "Cabin",
                    frame: AXRect(x: 100, y: 600, width: 130, height: 20),
                    value: "Economy")
            }, controls: [20])
        let nax = native.ax
        native.cu.sink.afterPost = { e in
            guard e.input == .button(.left), !e.down else { return }
            nax.add(30, role: "AXMenu", frame: AXRect(x: 90, y: 595, width: 160, height: 80), parent: 2)
            nax.add(
                31, role: "AXMenuItem", title: "Business class",
                frame: AXRect(x: 90, y: 600, width: 160, height: 24), parent: 30)
        }
        let near = try native.act(
            "choose", "Cabin", role: "AXPopUpButton", expected: "control", text: "Business")
        #expect(near.outcome?.outcome == .noEffect && ups(native).count == 1)  // closed, nothing chosen
    }

    @Test func aPlainFieldWithoutAListIsJustTyped() throws {
        let r = MapRig()
        let ax = r.ax
        let typed = Locked<[UInt16]>([])
        r.cu.sink.afterPost = { e in
            if e.input == .button(.left), !e.down { ax.setFocus(13) }
            if e.down, !e.text.isEmpty {
                typed.set(typed.get() + e.text)
                ax.setValue(13, String(decoding: typed.get(), as: UTF16.self))
            }
        }
        let done = try r.act("choose", "Search", role: "AXTextField", expected: "control", text: "Dubai")
        #expect(done.outcome?.outcome == .confirmed && done.outcome?.effectSeen == .text)
        let secret = try MapRig().act(
            "choose", "Password", role: "AXSecureTextField", expected: "control", text: "x", sensitive: true)
        #expect(secret.reason == .secureField)
    }

    @Test func aSelectAllThatDidntTakeIsRetriedThenNeverTypedOver() throws {
        let r = MapRig()
        r.ax.setFocus(13)
        r.ax.setValue(13, "Dubai (DXB)")
        r.ax.setAttr(13, "AXNumberOfCharacters", "11")
        r.ax.setAttr(13, "AXSelectedTextRange", "10,0")  // the caret, not the whole text
        let done = try r.act("type", "Search", role: "AXTextField", expected: "text", text: "Dub")
        #expect(done.status == .failed && r.cu.sink.events.filter { !$0.text.isEmpty }.isEmpty)
        let fixed = MapRig()
        fixed.ax.setFocus(13)
        fixed.ax.setValue(13, "Dubai (DXB)")
        fixed.ax.setAttr(13, "AXNumberOfCharacters", "11")
        fixed.ax.setAttr(13, "AXSelectedTextRange", "0,11")
        let ax = fixed.ax
        fixed.cu.sink.afterPost = { e in if e.down, !e.text.isEmpty { ax.setValue(13, "Dub") } }
        // the field already contained the text: the changed value still confirms it (read back)
        let typed = try fixed.act("type", "Search", role: "AXTextField", expected: "text", text: "Dub")
        #expect(typed.outcome?.outcome == .confirmed && typed.outcome?.effectSeen == .text)
    }

    @Test func aNativeDateFieldGetsItsSegmentsTypedInTheirOrder() throws {
        let r = rig(
            { ax in
                ax.add(
                    20, role: "AXDateField", title: "Depart",
                    frame: AXRect(x: 100, y: 600, width: 125, height: 22))
                ax.add(21, role: "AXGroup", frame: AXRect(x: 102, y: 602, width: 100, height: 18), parent: 20)
                for (n, (id, name)) in [(22, "Day Depart"), (23, "Month Depart"), (24, "Year Depart")]
                    .enumerated()
                {
                    ax.add(
                        id, role: "AXIncrementor", title: name,
                        frame: AXRect(x: 102 + Double(30 * n), y: 602, width: 20, height: 18), value: "0",
                        parent: 21)
                }
            }, controls: [20])
        let ax = r.ax
        let typed = Locked<String>("")
        r.cu.sink.afterPost = { e in
            if e.input == .button(.left), !e.down { ax.setFocus(22) }
            if e.down, !e.text.isEmpty {
                typed.set(typed.get() + String(decoding: e.text, as: UTF16.self))
                let t = typed.get()
                if t.count == 2 { ax.setValue(22, String(Int(t)!)) }
                if t.count == 4 { ax.setValue(23, String(Int(t.suffix(2))!)) }
                if t.count == 8 { ax.setValue(24, String(t.suffix(4))) }
            }
        }
        let done = try r.act("choose", "Depart", role: "AXDateField", expected: "control", text: "2027-01-03")
        #expect(done.outcome?.outcome == .confirmed && typed.get() == "03012027")
        let again = try r.act(
            "choose", "Depart", role: "AXDateField", expected: "control", text: "2027-01-03")
        #expect(again.outcome?.effectSeen == MapEffect.none)
    }

    @Test func aTextDateIsTypedInItsPlaceholdersFormatAndAReadOnlyOneIsNoEffect() throws {
        let r = MapRig()
        r.ax.setAttr(13, "AXPlaceholderValue", "DD/MM/YYYY")
        let ax = r.ax
        let typed = Locked<[UInt16]>([])
        r.cu.sink.afterPost = { e in
            if e.input == .button(.left), !e.down { ax.setFocus(13) }
            if e.down, !e.text.isEmpty {
                typed.set(typed.get() + e.text)
                ax.setValue(13, String(decoding: typed.get(), as: UTF16.self))
            }
        }
        let done = try r.act("choose", "Search", role: "AXTextField", expected: "control", text: "2027-01-03")
        #expect(done.outcome?.outcome == .confirmed && ax.value(mn(13), max: 20) == "03/01/2027")
        let readOnly = MapRig()
        let rax = readOnly.ax
        readOnly.cu.sink.afterPost = { e in if e.input == .button(.left), !e.down { rax.setFocus(13) } }
        let ignored = try readOnly.act(
            "choose", "Search", role: "AXTextField", expected: "control", text: "2027-01-03")
        #expect(ignored.outcome?.outcome == .noEffect)
    }

    @Test func aClickThatOnlyRedrawsNearbyTextIsSeen() throws {
        let r = rig(
            { ax in
                ax.add(
                    20, role: "AXButton", title: "Next month",
                    frame: AXRect(x: 500, y: 300, width: 20, height: 20))
                ax.add(
                    21, role: "AXStaticText", frame: AXRect(x: 380, y: 300, width: 110, height: 20),
                    value: "December 2026")
                ax.add(
                    22, role: "AXStaticText", frame: AXRect(x: 380, y: 800, width: 110, height: 20),
                    value: "far")
                ax.lock.withLock { ax.statics = [21, 22] }
            }, controls: [20])
        let ax = r.ax
        r.cu.sink.afterPost = { e in if e.input == .button(.left), !e.down { ax.setValue(21, "January 2027") }
        }
        let done = try r.act("click", "Next month", role: "AXButton", expected: "any")
        #expect(done.outcome?.outcome == .confirmed && done.outcome?.effectSeen == .layout)
        let far = rig(
            { ax in
                ax.add(
                    20, role: "AXButton", title: "Next month",
                    frame: AXRect(x: 500, y: 300, width: 20, height: 20))
                ax.add(
                    22, role: "AXStaticText", frame: AXRect(x: 380, y: 800, width: 110, height: 20),
                    value: "far")
                ax.lock.withLock { ax.statics = [22] }
            }, controls: [20])
        let fax = far.ax
        far.cu.sink.afterPost = { e in if e.input == .button(.left), !e.down { fax.setValue(22, "changed") } }
        let none = try far.act("click", "Next month", role: "AXButton", expected: "any")
        #expect(none.outcome?.outcome == .noEffect)  // a text far from the target doesn't count
    }

    @Test func valuesMatchExactThenStartsThenContains() {
        #expect(MapForms.score("economy", "Economy") == 3)
        #expect(MapForms.score("Dubai", "Dubai (DXB)") == 2)
        #expect(MapForms.score("DXB", "Dubai (DXB)") == 1)
        #expect(MapForms.score("Du", "Dubai (DXB)") == 2 && MapForms.score("ub", "Dubai") == 0)
        #expect(MapForms.score("Zürich", "zurich (ZRH)") == 2)
        #expect(MapForms.score("Dubai DXB", "Dubai (DXB)") == 1)  // every word said
        #expect(MapForms.score("Dubai LHR", "Dubai (DXB)") == 0)
        #expect(MapForms.firstWord("Dubai DXB") == "Dubai" && MapForms.firstWord("Dubai") == nil)
    }

    @Test func datesParseFormatAndReadBack() throws {
        #expect(MapDates.iso("2027-02-31") == nil && MapDates.iso("2027-1-3") == nil)
        let day = try #require(MapDates.iso("2027-01-03"))
        #expect(MapDates.format(placeholder: "MM/DD/YYYY") == "MM/dd/yyyy")
        #expect(MapDates.format(placeholder: "Pick a date") == nil)
        #expect(MapDates.text(day, format: "MM/dd/yyyy") == "01/03/2027")
        #expect(MapDates.reads("3 January 2027", as: day, numeric: "dd/MM/yyyy"))
        #expect(MapDates.reads("03/01/2027", as: day, numeric: "dd/MM/yyyy"))
        #expect(!MapDates.reads("03/01/2027", as: day, numeric: "MM/dd/yyyy"))
        #expect(MapDates.order(names: ["Month x", "Day x", "Year x"]) == ["M", "d", "y"])
        #expect(
            MapDates.order(names: ["a", "b", "c"], locale: Locale(identifier: "en_US")) == ["M", "d", "y"])
        #expect(
            MapDates.order(names: ["a", "b", "c"], locale: Locale(identifier: "en_GB")) == ["d", "M", "y"])
    }
}
