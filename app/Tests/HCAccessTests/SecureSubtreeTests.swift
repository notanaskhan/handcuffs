import HCAccess
import Testing

/// A secure field's subtree may hold its text (e.g. a static-text child); it is never walked.
extension HCAccessWalkTests {
    /// Window > group > [secure parent > static text "SENTINEL-child"], then an unlabelled button.
    private func secureParentTree(
        role: String, subrole: String? = nil, fault: (AXAttr, FakeAXBackend.Fault)? = nil
    ) -> (FakeAXBackend, parent: Int, child: Int) {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        let group = fake.add(element("AXGroup"), under: window)
        let parent = fake.add(element(role, subrole: subrole), under: group)
        if let fault { fake.inject(fault.1, fault.0, at: parent) }
        let child = fake.add(
            element("AXStaticText", title: "SENTINEL-title", value: .string("SENTINEL-child")), under: parent)
        fake.add(element("AXButton"), under: parent)
        fake.add(element("AXButton"), under: group)
        return (fake, parent, child)
    }

    private func expectSubtreeSealed(_ fake: FakeAXBackend, child: Int, result: WalkResult) {
        #expect(!fake.requested(.value, at: child))
        #expect(!fake.requested(.title, at: child))
        let texts = result.rows.flatMap { [$0.label, $0.value, $0.near] }.compactMap { $0 }
        #expect(!texts.contains { $0.contains("SENTINEL") }, "\(texts)")
        #expect(result.secureChildrenSkipped == 2)
    }

    @Test func secureRoleParentSubtreeIsNotWalked() {
        let (fake, _, child) = secureParentTree(role: "AXSecureTextField")
        let result = walk(fake)
        expectSubtreeSealed(fake, child: child, result: result)
        #expect(result.rows.map(\.role) == ["AXWindow", "AXSecureTextField", "AXButton"])
        #expect(result.rows.last?.near == nil)
    }

    @Test func secureSubroleParentSubtreeIsNotWalked() {
        let (fake, _, child) = secureParentTree(role: "AXTextField", subrole: "AXSecureTextField")
        let result = walk(fake)
        expectSubtreeSealed(fake, child: child, result: result)
        #expect(result.rows.map(\.role) == ["AXWindow", "AXTextField", "AXButton"])
    }

    @Test func secureParentWithThrowingRoleSubtreeIsNotWalked() {
        let (fake, _, child) = secureParentTree(
            role: "AXTextField", subrole: "AXSecureTextField", fault: (.role, .throw))
        let result = walk(fake)
        expectSubtreeSealed(fake, child: child, result: result)
        #expect(result.errors == 1)
    }

    @Test func throwingRoleAndSubrolePairSealsSubtree() {
        let (fake, parent, child) = secureParentTree(role: "AXSecureTextField", fault: (.role, .throw))
        fake.inject(.throw, .subrole, at: parent)
        let result = walk(fake)
        expectSubtreeSealed(fake, child: child, result: result)
        #expect(result.errors == 2)
    }

    @Test func throwingSubroleOnStructuralNodeSealsSubtree() {
        let (fake, parent, child) = secureParentTree(role: "AXGroup", fault: (.subrole, .throw))
        let result = walk(fake)
        expectSubtreeSealed(fake, child: child, result: result)
        #expect(fake.requested(.children, at: parent))
        #expect(result.errors == 1)
    }

    @Test func roleFailedNonSecureParentStillWalksSubtree() {
        let (fake, _, child) = secureParentTree(role: "AXGroup", fault: (.role, .throw))
        let result = walk(fake)
        #expect(fake.requested(.value, at: child))
        #expect(result.rows.contains { $0.value == "SENTINEL-child" })
        #expect(result.secureChildrenSkipped == 0)
    }

    @Test func labelIsCappedBeforeTrimming() throws {
        let (fake, _) = groupOf([element("AXButton", title: String(repeating: " ", count: 1_999) + "ab")])
        #expect(try #require(walk(fake).rows.last).label == "a")
    }
}
