import HCAccess
import Testing

@testable import HCClient

/// 2026-12-25: the judged element is the control that takes the click, not its icon or text child.
@Suite struct CuControlTests {
    struct Tree {
        var roles: [Int: String] = [:]
        var labels: [Int: String] = [:]
        var parents: [Int: Int] = [:]
        var pressable: Set<Int> = []
        var unreadable: Set<Int> = []
        func walk(_ from: Int) -> (AXNode, [AXNode]) {
            CuControl.promote(
                axn(from), role: { n in roles.first { axn($0.key) == n }?.value },
                label: { n in labels.first { axn($0.key) == n }?.value },
                parent: { n in parents.first { axn($0.key) == n }.map { axn($0.value) } },
                actions: { n in
                    if unreadable.contains(where: { axn($0) == n }) { return nil }
                    return pressable.contains(where: { axn($0) == n }) ? ["AXPress"] : []
                })
        }
    }

    @Test func anIconInsideASendButtonIsJudgedAsTheButton() {
        let t = Tree(
            roles: [1: "AXImage", 2: "AXGroup", 3: "AXButton"], labels: [3: "Send"], parents: [1: 2, 2: 3])
        let (control, inside) = t.walk(1)
        #expect(control == axn(3) && inside == [axn(1), axn(2)])
    }

    @Test func aThumbnailImageInsideALinkIsJudgedAsTheLink() {
        let t = Tree(roles: [5: "AXImage", 6: "AXLink"], labels: [6: "lo-fi beats"], parents: [5: 6])
        #expect(t.walk(5).0 == axn(6))
    }

    @Test func aControlAtThePointIsItself() {
        let t = Tree(roles: [7: "AXButton"], labels: [7: "Play"], parents: [7: 8])
        let (control, inside) = t.walk(7)
        #expect(control == axn(7) && inside.isEmpty)
    }

    @Test func aNamedContainerOrNoControlKeepsTheDeepestElement() {
        let row = Tree(
            roles: [1: "AXStaticText", 2: "AXGroup", 3: "AXButton"], labels: [2: "Flight 3"],
            parents: [1: 2, 2: 3])
        #expect(row.walk(1) == (axn(1), []))  // a labelled group stops the walk
        let none = Tree(roles: [1: "AXStaticText", 2: "AXWebArea"], parents: [1: 2])
        #expect(none.walk(1) == (axn(1), []))
    }

    /// Security check HIGH: a hidden delete icon with its own handler inside a message link is never judged as
    /// the link (live: Chrome reports AXPress on the `<div onclick>`).
    @Test func aClickableChildIsNeverJudgedAsItsLink() {
        var t = Tree(
            roles: [1: "AXImage", 2: "AXGroup", 3: "AXLink"], labels: [3: "Message from Bob"],
            parents: [1: 2, 2: 3], pressable: [2])
        #expect(t.walk(1) == (axn(1), []))
        t.pressable = [1]
        #expect(t.walk(1) == (axn(1), []))
        t.pressable = []
        t.unreadable = [2]
        #expect(t.walk(1) == (axn(1), []))  // unreadable actions: fail safe
    }

    @Test func labelledImagesAndCustomElementsDoNotPass() {
        let image = Tree(roles: [1: "AXImage", 2: "AXButton"], labels: [1: "Trash"], parents: [1: 2])
        #expect(image.walk(1) == (axn(1), []))
        let custom = Tree(roles: [1: "AXUnknown", 2: "AXLink"], labels: [2: "Home"], parents: [1: 2])
        #expect(custom.walk(1) == (axn(1), []))
    }

    @Test func onlyJudgeTimeContainersMayLieBetweenThePointAndTheControl() {
        let judgeTime = [axn(1), axn(2)]
        let chain = [
            CuLink(node: axn(1), role: "AXImage", label: nil),
            CuLink(node: axn(2), role: "AXGroup", label: nil),
            CuLink(node: axn(3), role: "AXButton", label: "Send"),
        ]
        #expect(CuIdentity.under(axn(3), chain, inside: judgeTime))
        let revealed = [
            CuLink(node: axn(9), role: "AXGroup", label: nil),
            CuLink(node: axn(3), role: "AXButton", label: "Send"),
        ]
        #expect(!CuIdentity.under(axn(3), revealed, inside: judgeTime))  // a new container appeared: refused
    }

    /// A hover swaps in a wrapper: a large inert one (a video preview) passes, a small one (a trash icon) or a
    /// clickable one refuses.
    @Test func aHoverWrapperPassesOnlyWhenInertAndLarge() {
        let control = AXRect(x: 0, y: 0, width: 200, height: 100)
        func chain(_ wrapper: CuLink) -> [CuLink] {
            [wrapper, CuLink(node: axn(3), role: "AXLink", label: "lo-fi beats", frame: control)]
        }
        let preview = CuLink(
            node: axn(9), role: "AXGroup", label: nil, inert: true,
            frame: AXRect(x: 0, y: 0, width: 200, height: 90))
        #expect(CuIdentity.under(axn(3), chain(preview)))
        var icon = preview
        icon.frame = AXRect(x: 180, y: 0, width: 20, height: 20)
        #expect(!CuIdentity.under(axn(3), chain(icon)))
        var clickable = preview
        clickable.inert = false
        #expect(!CuIdentity.under(axn(3), chain(clickable)))
    }
}
