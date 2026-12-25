import Foundation
import HCAccess
import HCProtocol
import Testing

@testable import HCClient

/// v1.26 Lists input (plan § 10.3): ancestry up to 8 levels and the visible texts, read once per build.
@Suite struct MapListsTests {
    /// area 3 > list 30 (AXList) > cards 31, 32 (AXGroup) > a "Select" button and a price text each.
    func scene() -> FakeMapAX {
        let ax = FakeMapAX()
        ax.add(30, role: "AXList", frame: AXRect(x: 100, y: 200, width: 400, height: 300))
        for (card, button, price) in [(31, 41, 51), (32, 42, 52)] {
            ax.add(card, role: "AXGroup", parent: 30)
            ax.add(button, role: "AXButton", title: "Select", parent: card)
            ax.add(price, role: "AXStaticText", value: "$\(card)", parent: card)
        }
        ax.add(60, role: "AXGroup", subrole: "AXLandmarkNavigation")
        ax.add(61, role: "AXLink", title: "Home", parent: 60)
        ax.add(62, role: "AXSecureTextField", title: "Password", value: "hunter2", parent: 60)
        ax.controls = [41, 42, 61, 62]
        ax.statics = [51, 52, 62]
        return ax
    }

    func built(_ ax: FakeMapAX, lists: Bool) throws -> MapSnapshot {
        guard
            case .map(let s) = mapReader(ax).build(
                pid: 42, text: nil, boxes: false, lists: lists, previous: nil)
        else { throw CancellationError() }
        return s
    }

    @Test func elementsAndTextsNameTheirAncestorsOnce() throws {
        let snap = try built(scene(), lists: true)
        #expect(snap.groups.map(\.role) == ["AXGroup", "AXList", "AXGroup", "AXGroup"])
        let byRole = Dictionary(grouping: snap.groups, by: \.id)
        let card1 = try #require(snap.elements[0].group)
        let card2 = try #require(snap.elements[1].group)
        #expect(card1 != card2)
        #expect(byRole[card1]?.first?.parent == byRole[card2]?.first?.parent)
        #expect(snap.texts.map(\.label) == ["$31", "$32"])
        #expect(snap.texts.map(\.group) == [card1, card2])
        let nav = try #require(snap.elements[2].group)
        #expect(byRole[nav]?.first?.subrole == "AXLandmarkNavigation")
        #expect(byRole[nav]?.first?.parent == nil)  // the web area ends the chain
    }

    @Test func secureFieldsNeverBecomeTextsAndNoListsMeansNoGroups() throws {
        let ax = scene()
        let snap = try built(ax, lists: true)
        #expect(!ax.valueReads.contains(62))
        #expect(!snap.texts.contains { $0.label == "hunter2" })
        let plain = try built(scene(), lists: false)
        #expect(plain.groups.isEmpty && plain.texts.isEmpty && plain.elements.allSatisfy { $0.group == nil })
    }

    @Test func theChainStopsAfterEightLevels() throws {
        let ax = FakeMapAX()
        var parent = 3
        for id in 100..<112 {
            ax.add(id, role: "AXGroup", parent: parent)
            parent = id
        }
        ax.add(200, role: "AXButton", title: "Deep", parent: parent)
        ax.controls = [200]
        let snap = try built(ax, lists: true)
        #expect(snap.groups.count == 8)
        #expect(snap.groups.last?.parent == nil)
    }

    @Test func theWireBodyCarriesGroupsAndTexts() throws {
        let snap = try built(scene(), lists: true)
        let body = snap.elements[0].body
        #expect(body.group == snap.elements[0].group)
        #expect(snap.groups[0].body.subrole == nil && snap.groups[3].body.subrole == "AXLandmarkNavigation")
    }
}

@Suite struct MapListsCacheTests {
    @Test func parentLinksAreReadOncePerAreaAndTextFieldsHaveNoAncestry() throws {
        let ax = MapListsTests().scene()
        ax.add(70, role: "AXTextField", title: "Search", parent: 30)
        ax.controls = [41, 42, 61, 62, 70]
        let reader = mapReader(ax)
        guard
            case .map(let first) = reader.build(pid: 42, text: nil, boxes: false, lists: true, previous: nil)
        else { throw CancellationError() }
        #expect(first.elements.first { $0.role == "AXTextField" }?.group == nil)
        let firstReads = ax.parentReads
        guard
            case .map(let second) = reader.build(
                pid: 42, text: nil, boxes: false, lists: true, previous: first)
        else { throw CancellationError() }
        // the ancestry's links come from the cache (only the reader's own near-text walk reads again)
        #expect(ax.parentReads - firstReads < firstReads)
        #expect(second.groups.count == first.groups.count && second.texts == first.texts)
    }
}

@Suite struct MapListsFieldTextTests {
    @Test func textInsideAFieldNeverTravels() throws {
        let ax = MapListsTests().scene()
        ax.add(80, role: "AXTextArea", title: "Message", parent: 30)
        ax.add(81, role: "AXGroup", parent: 80)
        ax.add(82, role: "AXStaticText", value: "my draft reply", parent: 81)
        ax.add(83, role: "AXTextField", title: "Card number", parent: 30)
        ax.add(84, role: "AXStaticText", value: "4242 4242 4242 4242", parent: 83)
        ax.statics = [51, 52, 82, 84]
        guard
            case .map(let snap) = mapReader(ax).build(
                pid: 42, text: nil, boxes: false, lists: true, previous: nil)
        else { throw CancellationError() }
        #expect(snap.texts.map(\.label) == ["$31", "$32"])
    }
}
