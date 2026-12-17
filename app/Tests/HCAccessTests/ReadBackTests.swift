import Foundation
import HCAccess
import HCAccessTestSupport
import Testing

/// F057 (docs/sprints/F057.md § 4.1 R1–R7 and § 14): the read-back snapshot and its comparison, pure over
/// FakeAXBackend.
@Suite struct ReadBackTests {
    final class Now: @unchecked Sendable {
        var ns: Int64 = 0
    }

    static func take(
        _ scene: PressScene, actions: Bool = false, now: Now = Now(), cancel: @escaping () -> Bool = { false }
    ) -> ReadBack.Snapshot {
        ReadBack.take(
            scene.backend.node(scene.target), pid: 4242, backend: scene.backend, withActions: actions,
            nowNs: { now.ns }, isCancelled: cancel)
    }

    /// Snapshot, change, snapshot, compare.
    static func verdict(_ scene: PressScene, _ change: (PressScene) -> Void) -> ReadBack.Verdict {
        let before = take(scene, actions: true)
        change(scene)
        return ReadBack.compare(before, take(scene), target: scene.backend.node(scene.target))
    }

    static func ipc(_ backend: FakeAXBackend) -> [FakeAXBackend.Call] {
        backend.calls.filter { !$0.isSetTimeout }
    }

    // R1
    @Test func aCounterSiblingChangeIsChanged() {
        let scene = PressScene()
        #expect(Self.verdict(scene) { $0.backend.update($0.counter) { $0.value = .string("1") } } == .changed)
    }

    // R2: each field alone.
    static let changes: [(String, @Sendable (PressScene) -> Void)] = [
        ("title", { s in s.backend.update(s.target) { $0.title = "Renamed" } }),
        ("description", { s in s.backend.update(s.target) { $0.description = "now on" } }),
        ("selected", { s in s.backend.update(s.target) { $0.selected = true } }),
        ("expanded", { s in s.backend.update(s.target) { $0.expanded = true } }),
        ("children", { s in s.backend.add(.init(role: "AXImage"), under: s.target) }),
        ("window title", { s in s.backend.update(s.window) { $0.title = "Counter — Edited" } }),
        ("sheet", { s in s.backend.add(.init(role: "AXSheet"), under: s.window) }),
        ("windows", { s in s.backend.add(.init(role: "AXWindow", title: "Second")) }),
        (
            "focused window",
            { s in
                let other = s.backend.add(.init(role: "AXWindow", title: "Other"))
                s.backend.focusedWindow = other
                s.backend.remove(other)
                s.backend.invalid.remove(other)
            }
        ),
        ("sibling text", { s in s.backend.update(s.counter) { $0.value = .string("7") } }),
        ("sibling role", { s in s.backend.update(s.extras[0]) { $0.role = "AXLink" } }),
        ("sibling count", { s in s.addSibling(.init(role: "AXButton", title: "New")) }),
        ("gone", { s in s.backend.remove(s.target) }),
    ]

    @Test(arguments: changes.indices) func eachFieldAloneIsChanged(_ at: Int) {
        let (name, change) = Self.changes[at]
        #expect(Self.verdict(PressScene(), change) == .changed, "\(name)")
    }

    @Test func aCheckboxValueIsChanged() {
        let scene = PressScene(role: "AXCheckBox", title: "I agree")
        scene.backend.update(scene.target) { $0.value = .number(0) }
        #expect(Self.verdict(scene) { $0.backend.update($0.target) { $0.value = .number(1) } } == .changed)
    }

    /// R2 (§ 14.7, M30): focus moving from one other element to another counts.
    @Test func focusMovingFromAToBIsChanged() {
        let scene = PressScene()
        scene.backend.focusedElement = scene.extras[0]
        #expect(Self.verdict(scene) { $0.backend.focusedElement = $0.extras[1] } == .changed)
    }

    /// R3 (M10): focus moving onto the target itself never counts.
    @Test func focusMovingOntoTheTargetIsNotAChange() {
        let scene = PressScene()
        scene.backend.focusedElement = scene.extras[0]
        #expect(Self.verdict(scene) { $0.backend.focusedElement = $0.target } == .same(complete: true))
    }

    // R4
    @Test func identicalCompleteSnapshotsAreTheSame() {
        let scene = PressScene()
        #expect(Self.verdict(scene) { _ in } == .same(complete: true))
        #expect(Self.take(scene).isComplete)
    }

    @Test func anUnknownFieldOnEitherSideIsIncomplete() {
        let scene = PressScene()
        let before = Self.take(scene, actions: true)
        scene.backend.inject(.throw, .title, at: scene.extras[1])
        let after = Self.take(scene)
        #expect(after.siblings.contains { $0.text == .unknown })
        let target = scene.backend.node(scene.target)
        #expect(ReadBack.compare(before, after, target: target) == .same(complete: false))
        #expect(ReadBack.compare(after, before, target: target) == .same(complete: false))
    }

    /// § 14.4 (M22, M28): an unknown side never counts as a change, the window count included.
    @Test func anUnknownSideIsNeverAChange() {
        let scene = PressScene()
        let before = Self.take(scene, actions: true)
        scene.backend.windowsFault = .throw
        scene.backend.add(.init(role: "AXWindow", title: "Second"))
        let after = Self.take(scene)
        #expect(after.windowCount == .unknown)
        #expect(
            ReadBack.compare(before, after, target: scene.backend.node(scene.target))
                == .same(complete: false))
    }

    /// § 14.4 (M23): a timed-out target read after the press is unknown, never "gone".
    @Test func aTargetTimeoutIsNotGone() {
        let scene = PressScene()
        scene.backend.inject(.timeout, .role, at: scene.target)
        let shot = Self.take(scene)
        #expect(!shot.targetGone && shot.role == .unknown && !shot.isComplete)
    }

    @Test func moreThanEightSiblingsAreCapped() {
        let scene = PressScene(extras: 14)
        let shot = Self.take(scene)
        #expect(shot.neighboursCapped && shot.siblings.count == 8 && !shot.isComplete)
    }

    // R5 (M12): no value is read from text-entry, secure or unknown-role elements, target or sibling.
    @Test func valuesOfTextEntrySecureAndUnknownElementsAreNeverRead() {
        let canary = "CANARY-7d1f"
        let scene = PressScene(extras: 0)
        var guarded: [Int] = []
        for role in ["AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"] {
            guarded.append(scene.addSibling(.init(role: role, title: role, value: .string(canary))))
        }
        guarded.append(
            scene.addSibling(
                .init(role: "AXTextField", subrole: "AXSecureTextField", title: "Pin", value: .string(canary))
            ))
        guarded.append(scene.addSibling(.init(role: "AXSecureTextField", value: .string(canary))))
        let thrown = scene.addSibling(.init(role: "AXStaticText", value: .string(canary)))
        scene.backend.inject(.throw, .subrole, at: thrown)
        guarded.append(thrown)
        let odd = scene.addSibling(.init(role: "AXStaticText", value: .string(canary)))
        scene.backend.update(odd) { $0.raw[.role] = .number(3) }
        guarded.append(odd)
        let shot = Self.take(scene)
        for index in guarded { #expect(!scene.backend.requested(.value, at: index), "\(index)") }
        #expect(!"\(shot)".contains(canary))

        for role in ["AXTextField", "AXSearchField", "AXComboBox", "AXTextArea"] {
            let text = PressScene(role: role)
            text.backend.update(text.target) { $0.value = .string(canary) }
            let own = Self.take(text)
            #expect(!text.backend.requested(.value, at: text.target) && own.value == .missing)
        }
        let secure = PressScene(role: "AXCheckBox")
        secure.backend.update(secure.target) { $0.subrole = "AXSecureTextField" }
        _ = Self.take(secure)
        #expect(!secure.backend.requested(.value, at: secure.target))
    }

    // R6 (M21, LOW-2/LOW-3): ≤ 48 IPC calls in the worst case (a check box, so its value is read; a help-only
    // label; S0's identifier and parent reads), and the 8 siblings read are the nearest.
    @Test func aSnapshotMakesAtMost48CallsAndReadsTheNearestSiblings() {
        let scene = PressScene(role: "AXCheckBox", title: "", extras: 0)
        scene.backend.update(scene.target) { element in
            element.value = .number(0)
            element.help = "Agree"
        }
        var before: [Int] = []
        for n in 0..<20 { before.append(scene.addSibling(.init(role: "AXButton", title: "B\(n)"))) }
        let group = scene.group
        scene.backend.update(group) { element in
            element.children.removeAll { $0 == scene.target }
            element.children.insert(scene.target, at: 10)
        }
        let shot = Self.take(scene, actions: true)
        #expect(Self.ipc(scene.backend).count <= 48)
        #expect(shot.neighboursCapped && shot.siblings.count == 8)
        #expect(
            scene.backend.requested(.help, at: scene.target)
                && scene.backend.requested(.value, at: scene.target))
        #expect(scene.backend.calls.contains(.identifier(scene.target)))
        #expect(
            scene.backend.calls.contains(.identifier(group)) && scene.backend.requested(.subrole, at: group))
        let children = scene.backend.elements[group].children
        let nearest = Set([9, 11, 8, 12, 7, 13, 6, 14].map { children[$0] })
        let readRoles = Set(
            scene.backend.calls.compactMap { call -> Int? in
                if case .read(let index, .role) = call, index != scene.target { return index }
                return nil
            })
        #expect(readRoles == nearest)
    }

    /// § 14.8: a target past the first 64 children reads no siblings and is capped; counts stop at 65.
    @Test func aTargetPastSixtyFourChildrenIsCapped() {
        let scene = PressScene(extras: 0)
        for n in 0..<99 { scene.addSibling(.init(role: "AXButton", title: "R\(n)")) }
        scene.backend.update(scene.group) { element in
            element.children.removeAll { $0 == scene.target }
            element.children.insert(scene.target, at: 70)
        }
        let shot = Self.take(scene)
        #expect(shot.neighboursCapped && shot.siblings.isEmpty && shot.siblingCount == .value(65))
        #expect(
            !scene.backend.calls.contains { call in
                if case .read(let index, .role) = call { return index != scene.target }
                return false
            })
    }

    @Test func aHugeListGrowingByOneIsNotAChange() {
        let scene = PressScene(extras: 0)
        for n in 0..<999 { scene.addSibling(.init(role: "AXButton", title: "R\(n)")) }
        let verdict = Self.verdict(scene) { $0.addSibling(.init(role: "AXButton", title: "R999")) }
        #expect(verdict == .same(complete: false))
    }

    // R7 (M19): the 100 ms budget and the stop flag are checked before every call.
    @Test func theBudgetEndsASlowSnapshot() {
        let scene = PressScene()
        let now = Now()
        scene.backend.onCall = { call in if !call.isSetTimeout { now.ns += 30_000_000 } }
        let shot = Self.take(scene, actions: true, now: now)
        #expect(Self.ipc(scene.backend).count <= 4)
        #expect(!shot.isComplete)
    }

    @Test func aStopEndsTheSnapshotBeforeTheNextCall() {
        let scene = PressScene()
        let shot = Self.take(scene, actions: true, cancel: { Self.ipc(scene.backend).count >= 3 })
        #expect(Self.ipc(scene.backend).count == 3)
        #expect(!shot.isComplete)
    }

    @Test func aTimeoutEndsTheSnapshot() {
        let scene = PressScene()
        scene.backend.inject(.timeout, .title, at: scene.target)
        _ = Self.take(scene, actions: true)
        let last = Self.ipc(scene.backend).last
        #expect(last == .read(scene.target, .title))
    }

    /// LOW-2: S0's label is the walker's (title > description > help, trimmed); help is read only when needed,
    /// and after the press none of these extra reads happen.
    @Test func theLabelIsReadLikeTheWalker() {
        let scene = PressScene(title: "  Increment \n")
        let shot = Self.take(scene, actions: true)
        #expect(ReadBack.label(shot) == "Increment")
        #expect(!scene.backend.requested(.help, at: scene.target))
        let help = PressScene(title: "")
        help.backend.update(help.target) { $0.help = "Add one" }
        #expect(ReadBack.label(Self.take(help, actions: true)) == "Add one")
        let after = PressScene()
        _ = Self.take(after)
        #expect(!after.backend.calls.contains(.identifier(after.target)))
        #expect(!after.backend.requested(.subrole, at: after.group))
    }

    /// LOW-3: the window-control family by identifier, and a title-bar parent by subrole or identifier.
    @Test func windowControlHintsAreRead() {
        let close = PressScene(title: "")
        close.backend.update(close.target) { $0.axIdentifier = "_XCUI:CloseWindow" }
        #expect(ReadBack.isWindowControl(Self.take(close, actions: true)))
        for id in ["_XCUI:MinimizeWindow", "_XCUI:ZoomWindow", "_XCUI:FullScreenWindow"] {
            let scene = PressScene()
            scene.backend.update(scene.target) { $0.axIdentifier = id }
            #expect(ReadBack.isWindowControl(Self.take(scene, actions: true)), "\(id)")
        }
        let bySubrole = PressScene()
        bySubrole.backend.update(bySubrole.group) { $0.subrole = "AXTitlebar" }
        #expect(ReadBack.isWindowControl(Self.take(bySubrole, actions: true)))
        let byID = PressScene()
        byID.backend.update(byID.group) { $0.axIdentifier = "_NSTitlebarContainerView" }
        #expect(ReadBack.isWindowControl(Self.take(byID, actions: true)))
        let plain = PressScene()
        plain.backend.update(plain.target) { $0.axIdentifier = "_XCUI:Increment" }
        #expect(!ReadBack.isWindowControl(Self.take(plain, actions: true)))
    }

    @Test func mayReadValueIsClosed() {
        #expect(ReadBack.mayReadValue(role: .value("AXStaticText"), subrole: .missing))
        #expect(ReadBack.mayReadValue(role: .value("AXCheckBox"), subrole: .value("AXSwitch")))
        #expect(!ReadBack.mayReadValue(role: .value("AXStaticText"), subrole: .unknown))
        #expect(!ReadBack.mayReadValue(role: .value("AXTextField"), subrole: .missing))
        #expect(!ReadBack.mayReadValue(role: .value("AXCheckBox"), subrole: .value("AXSecureTextField")))
        #expect(!ReadBack.mayReadValue(role: .unknown, subrole: .missing))
        #expect(!ReadBack.mayReadValue(role: .missing, subrole: .missing))
    }
}
