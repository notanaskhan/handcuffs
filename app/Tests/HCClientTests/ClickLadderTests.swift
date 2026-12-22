import Foundation
import HCAccess
import HCAccessTestSupport
import HCClient
import HCProtocol
import Testing

/// pointer-click ladder (ADR 0071; live 02:35 YouTube in Chrome, 03:12 "Music" in Music.app): a tap on any kind
/// of element, across app kinds. Fakes only. Each rung runs only when the one before it did nothing; a rung that
/// may have acted ends the tap.
@Suite(.serialized) struct ClickLadderTests {
    static func rect(_ x: Double, _ y: Double, _ w: Double = 100, _ h: Double = 20) -> AXRect {
        AXRect(x: x, y: y, width: w, height: h)
    }

    /// window "Counter" > group > [the scene's target, counter, extras] plus what each test adds to the group.
    func bench() -> PressBench { PressBench(PressScene(role: "AXButton", title: "Unused")) }

    func add(_ bench: PressBench, _ element: FakeAXBackend.Element, under parent: Int? = nil) -> Int {
        bench.backend.add(element, under: parent ?? bench.scene.group)
    }

    func noInput(_ bench: PressBench) { #expect(bench.rig.sink.attempts == 0) }

    // MARK: native sidebar row (Music / Finder / Mail)

    @Test func aSidebarRowsTextIsClickedBySelectingTheRow() throws {
        let bench = bench()
        let outline = add(bench, .init(role: "AXOutline", frame: Self.rect(100, 160, 200, 300)))
        let row = add(
            bench, .init(role: "AXRow", subrole: "AXOutlineRow", frame: Self.rect(100, 200, 200)),
            under: outline)
        bench.backend.update(row) {
            $0.selected = false
            $0.selectable = true
        }
        let cell = add(bench, .init(role: "AXCell", frame: Self.rect(100, 200, 200)), under: row)
        let text = add(
            bench, .init(role: "AXStaticText", title: "Music", frame: Self.rect(110, 202, 60)), under: cell)
        let outcome = try bench.press(text)
        #expect(outcome.status == .verified && outcome.via == .select, "\(outcome.label)")
        #expect(bench.backend.selects == [row] && bench.backend.presses.isEmpty)
        noInput(bench)
    }

    @Test func anAlreadySelectedRowIsVerifiedWithNoWrite() throws {
        let bench = bench()
        let row = add(bench, .init(role: "AXRow", frame: Self.rect(100, 200, 200)))
        bench.backend.update(row) {
            $0.selected = true
            $0.selectable = true
        }
        let text = add(
            bench, .init(role: "AXStaticText", title: "Music", frame: Self.rect(110, 202, 60)), under: row)
        let outcome = try bench.press(text)
        #expect(outcome.status == .verified && outcome.via == .select && bench.backend.selects.isEmpty)
    }

    @Test func aRowThatWontSelectIsNoEffectNeverAClickAfterIt() throws {
        let bench = bench()
        bench.backend.selectWorks = false
        let row = add(bench, .init(role: "AXRow", frame: Self.rect(100, 200, 200)))
        bench.backend.update(row) {
            $0.selected = false
            $0.selectable = true
        }
        let text = add(
            bench, .init(role: "AXStaticText", title: "Music", frame: Self.rect(110, 202, 60)), under: row)
        let outcome = try bench.press(text)
        #expect(outcome.status == .failed && outcome.reason == .noEffect && outcome.via == .select)
        noInput(bench)
    }

    // MARK: table cell

    @Test func aTableCellSelectsItsRow() throws {
        let bench = bench()
        let row = add(bench, .init(role: "AXRow", frame: Self.rect(100, 240, 400)))
        bench.backend.update(row) {
            $0.selected = false
            $0.selectable = true
        }
        let cell = add(
            bench, .init(role: "AXCell", title: "Invoice 12", frame: Self.rect(100, 240, 120)), under: row)
        let outcome = try bench.press(cell)
        #expect(outcome.status == .verified && outcome.via == .select && bench.backend.selects == [row])
    }

    @Test func aCollectionCellWithNoRowSelectsItself() throws {
        let bench = bench()
        let cell = add(bench, .init(role: "AXCell", title: "Photo 3", frame: Self.rect(100, 240, 120, 120)))
        bench.backend.update(cell) {
            $0.selected = false
            $0.selectable = true
        }
        let outcome = try bench.press(cell)
        #expect(outcome.status == .verified && outcome.via == .select && bench.backend.selects == [cell])
    }

    // MARK: tab

    @Test func aTabIsPressed() throws {
        let bench = bench()
        bench.backend.onPress = { fake, index in fake.update(index) { $0.selected = true } }
        let tabs = add(bench, .init(role: "AXTabGroup", frame: Self.rect(100, 300, 400, 30)))
        let tab = add(
            bench, .init(role: "AXRadioButton", title: "General", frame: Self.rect(100, 300, 80, 30)),
            under: tabs)
        bench.backend.update(tab) {
            $0.selected = false
            $0.enabled = true
            $0.actions = ["AXPress"]
        }
        let outcome = try bench.press(tab)
        #expect(outcome.status == .verified && outcome.via == .press && bench.backend.presses == [tab])
    }

    // MARK: static text in a button

    @Test func aButtonsTextPressesTheButton() throws {
        let bench = bench()
        bench.scene.pressIncrements()
        let button = add(bench, .init(role: "AXButton", frame: Self.rect(100, 340, 80, 24)))
        bench.backend.update(button) {
            $0.enabled = true
            $0.actions = ["AXPress"]
        }
        let text = add(
            bench, .init(role: "AXStaticText", title: "Save", frame: Self.rect(110, 342, 40)), under: button)
        let outcome = try bench.press(text)
        #expect(outcome.status == .verified && outcome.via == .ancestorPress, "\(outcome.label)")
        #expect(bench.backend.presses == [button])
    }

    @Test func aDifferentlyLabelledButtonAroundTheTextIsNeverPressed() throws {
        let bench = bench()
        let button = add(
            bench, .init(role: "AXButton", title: "Delete account", frame: Self.rect(100, 340, 80, 24)))
        bench.backend.update(button) {
            $0.enabled = true
            $0.actions = ["AXPress"]
        }
        let text = add(
            bench, .init(role: "AXStaticText", title: "Continue", frame: Self.rect(110, 342, 40)),
            under: button)
        let outcome = try bench.press(text)
        #expect(outcome.status == .failed && outcome.reason == .unsupported)
        #expect(bench.backend.presses.isEmpty)
        noInput(bench)
    }

    @Test func aDisabledButtonAroundTheTextIsNeverPressed() throws {
        let bench = bench()
        let button = add(bench, .init(role: "AXButton", frame: Self.rect(100, 340, 80, 24)))
        bench.backend.update(button) {
            $0.enabled = false
            $0.actions = ["AXPress"]
        }
        let text = add(
            bench, .init(role: "AXStaticText", title: "Save", frame: Self.rect(110, 342, 40)), under: button)
        #expect(try bench.press(text).reason == .unsupported)
        #expect(bench.backend.presses.isEmpty)
    }

    // MARK: pop-up and menu

    @Test func aPopUpOfferingOnlyShowMenuOpensItsMenu() throws {
        let bench = PressBench(PressScene(role: "AXPopUpButton", title: "Sort by"))
        bench.backend.update(bench.scene.target) { $0.actions = ["AXShowMenu"] }
        bench.backend.onPress = { fake, index in fake.update(index) { $0.expanded = true } }
        let outcome = try bench.press()
        #expect(outcome.via == .showMenu && outcome.status == .verified, "\(outcome.label)")
        #expect(bench.backend.performed.map(\.1) == [.showMenu])
    }

    @Test func aMenuItemOfferingOnlyPickIsPicked() throws {
        let bench = PressBench(PressScene(role: "AXMenuItem", title: "Copy"))
        bench.scene.pressIncrements()
        bench.backend.update(bench.scene.target) { $0.actions = ["AXPick"] }
        let outcome = try bench.press()
        #expect(outcome.via == .pick && outcome.status == .verified, "\(outcome.label)")
        #expect(bench.backend.performed.map(\.1) == [.pick])
    }

    @Test func aPressThatIsUnsupportedGoesOnButAPressThatMayHaveLandedNeverDoes() throws {
        let unsupported = PressBench(PressScene(role: "AXPopUpButton", title: "Sort by"))
        unsupported.backend.update(unsupported.scene.target) { $0.actions = ["AXPress", "AXShowMenu"] }
        unsupported.backend.codes = [.press: .actionUnsupported]
        _ = try unsupported.press()
        #expect(unsupported.backend.performed.map(\.1) == [.press])  // rung 4 needs AXPress absent
        let landed = PressBench(PressScene(role: "AXMenuItem", title: "Copy"))
        landed.backend.update(landed.scene.target) { $0.actions = ["AXPress", "AXPick"] }
        let outcome = try landed.press()  // success, nothing seen
        #expect(outcome.status == .failed && outcome.reason == .noEffect && outcome.via == .press)
        #expect(landed.backend.performed.count == 1)
    }

    // MARK: the reply

    @Test func theReplyCarriesTheRungAndNeverOnARefusal() throws {
        let bench = bench()
        bench.scene.pressIncrements()
        let message = try bench.act(bench.scene.target)
        guard case .act(let body) = message.body else { throw LiveRigError.noAct }
        let done = ActExecutor.Outcome(
            status: .verified, reason: nil, actUs: 1, verifyUs: 1, via: .ancestorPress)
        let reply = ActPath.reply(message, body, done, tsNs: 1)
        guard case .actResult(let result) = reply.body else { throw LiveRigError.noAct }
        #expect(result.via == .ancestorPress)
        let refused = ActPath.reply(
            message, body, .init(status: .refused, reason: .busy, via: .pointer), tsNs: 1)
        guard case .actResult(let none) = refused.body else { throw LiveRigError.noAct }
        #expect(none.via == nil)
    }
}
