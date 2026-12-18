import Foundation
import HCAccess
import HCAccessTestSupport
import Testing

extension HCAccessWalkTests {
    /// Security carve-out to contract Rev 2 item 3: a node whose role can't be read might be a secure
    /// field, so its row is skipped and its subtree is sealed (counted, never read), not walked.
    @Test func errorOnRoleSkipsRowAndSealsSubtree() throws {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        let broken = fake.add(element("AXToolbar", title: "Broken"), under: window)
        fake.inject(.throw, .role, at: broken)
        let inside = fake.add(element("AXButton", title: "Inside"), under: broken)
        fake.add(element("AXButton", title: "After"), under: window)
        let result = walk(fake)
        #expect(result.rows.map(\.label) == [nil, "After"])
        #expect(result.errors == 1)
        #expect(result.secureChildrenSkipped == 1)
        #expect(!fake.requests.contains { $0.index == inside })
        #expect(!result.truncated)
    }

    @Test func errorOnChildrenKeepsRowButSkipsSubtree() throws {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        let broken = fake.add(element("AXToolbar", title: "Bar"), under: window)
        fake.inject(.throw, .children, at: broken)
        fake.add(element("AXButton", title: "Hidden"), under: broken)
        fake.add(element("AXButton", title: "After"), under: window)
        let result = walk(fake)
        #expect(result.rows.map(\.label) == [nil, "Bar", "After"])
        #expect(result.errors == 1)
    }

    @Test func errorsOnRoleAndChildrenBothCountedAndWalkCompletes() throws {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        let first = fake.add(element("AXButton", title: "One"), under: window)
        let second = fake.add(element("AXGroup", title: "Two"), under: window)
        fake.add(element("AXButton", title: "Lost"), under: second)
        fake.add(element("AXButton", title: "Three"), under: window)
        fake.inject(.throw, .role, at: first)
        fake.inject(.throw, .children, at: second)
        let result = walk(fake)
        #expect(result.rows.map(\.label) == [nil, "Two", "Three"])
        #expect(result.errors == 2)
    }

    @Test func errorOnOtherAttributeNilsThatFieldAndCounts() throws {
        let cases: [(AXAttr, (WalkRow) -> Bool)] = [
            (.title, { $0.label == "Desc" }),
            (.value, { $0.value == nil }),
            (.position, { $0.frame == .zero }),
            (.size, { $0.frame == .zero }),
            (.enabled, { !$0.flags.contains(.enabled) }),
            (.selected, { !$0.flags.contains(.selected) }),
        ]
        for (attr, check) in cases {
            let (fake, indices) = groupOf([
                element(
                    "AXTextField", title: "Title", description: "Desc", value: .string("v"),
                    frame: AXRect(x: 5, y: 5, width: 5, height: 5))
            ])
            fake.update(indices[0]) {
                $0.enabled = true
                $0.selected = true
            }
            fake.inject(.throw, attr, at: indices[0])
            let result = walk(fake)
            let row = try #require(result.rows.last)
            #expect(row.role == "AXTextField", "\(attr)")
            #expect(check(row), "\(attr)")
            #expect(result.errors == 1, "\(attr)")
        }
    }

    @Test func missingAttributesAreNotErrors() throws {
        let (fake, indices) = groupOf([
            element(
                "AXTextField", title: "Name", value: .string("v"),
                frame: AXRect(x: 1, y: 1, width: 1, height: 1))
        ])
        for attr in AXAttr.allCases {
            fake.inject(.missing, attr, at: indices[0])
        }
        let result = walk(fake)
        #expect(result.errors == 0)
        // A missing role means "no role": the element is not emitted.
        #expect(result.rows.map(\.role) == ["AXWindow"])
    }

    @Test func missingValueAndFrameGiveNilAndZero() throws {
        let (fake, indices) = groupOf([element("AXTextField", title: "Name", value: .string("v"))])
        fake.inject(.missing, .value, at: indices[0])
        let result = walk(fake)
        let row = try #require(result.rows.last)
        #expect(row.value == nil)
        #expect(row.frame == .zero)
        #expect(result.errors == 0)
    }

    @Test func missingChildrenIsAnEmptySubtree() throws {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        fake.add(element("AXButton", title: "Gone"), under: window)
        fake.inject(.missing, .children, at: window)
        let result = walk(fake)
        #expect(result.rows.count == 1)
        #expect(result.errors == 0)
    }

    @Test func rootWindowsThrowingGivesEmptyResultWithOneError() {
        let fake = FakeAXBackend()
        fake.add(element("AXWindow", title: "W"))
        fake.windowsFault = .throw
        #expect(walk(fake) == WalkResult(rows: [], truncated: false, errors: 1))
    }

    @Test func zeroWindowsIsEmptyNotAnError() {
        #expect(walk(FakeAXBackend()) == WalkResult(rows: [], truncated: false, errors: 0))
        let fake = FakeAXBackend()
        fake.add(element("AXWindow", title: "W"))
        fake.windowsFault = .missing
        #expect(walk(fake) == WalkResult(rows: [], truncated: false, errors: 0))
    }

    @Test func settableErrorCountsAndDropsEditable() throws {
        let (fake, indices) = groupOf([element("AXTextField", title: "Name", value: .string("v"))])
        fake.update(indices[0]) { $0.valueSettable = true }
        let ok = try #require(walk(fake).rows.last)
        #expect(ok.flags == [.editable])
        #expect(ok.value == "v")
        fake.update(indices[0]) { $0.settableFault = .throw }
        let result = walk(fake)
        #expect(result.rows.last?.flags == [])
        #expect(result.errors == 1)
    }

    @Test func fakeTreeJSONRejectsBadInput() {
        #expect(throws: (any Error).self) {
            try FakeAXBackend(json: Data(#"{"windows":[{"frame":[1,2]}]}"#.utf8))
        }
        #expect(throws: (any Error).self) {
            try FakeAXBackend(json: Data(#"{"windows":[{"faults":{"selectedText":"throw"}}]}"#.utf8))
        }
        #expect(throws: (any Error).self) {
            try FakeAXBackend(json: Data(#"{"windows":[{"faults":{"role":"x"}}]}"#.utf8))
        }
    }

    @Test func fakeTreeJSONInjectsFaults() throws {
        let json =
            #"{"windows":[{"role":"AXWindow","children":[{"role":"AXButton","faults":{"role":"throw"}}]}]}"#
        let result = walk(try FakeAXBackend(json: Data(json.utf8)))
        #expect(result.rows.map(\.role) == ["AXWindow"])
        #expect(result.errors == 1)
    }
}
