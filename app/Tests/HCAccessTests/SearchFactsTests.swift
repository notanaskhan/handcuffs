import HCAccess
import HCAccessTestSupport
import HCProtocol
import Testing

/// F186 (docs/sprints/F186.md § 1.7, R2-6): each row's raw subrole (when it is a valid role string) and whether
/// it sits under an `AXWebArea` (`inWeb`: true, false, or nil when an ancestor's role couldn't be verified).
/// No new AX read: the subrole comes from the read the walk already makes, and `inWeb` is inherited.
extension HCAccessWalkTests {
    private func rows(_ fake: FakeAXBackend) -> [String: WalkRow] {
        Dictionary(
            walk(fake).rows.compactMap { row in row.label.map { ($0, row) } }, uniquingKeysWith: { a, _ in a }
        )
    }

    private func standardWindow(_ fake: FakeAXBackend) -> Int {
        fake.add(element("AXWindow", title: "Doc", subrole: "AXStandardWindow"))
    }

    @Test func nativeSearchFieldHasItsSubroleOutsideTheWeb() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        fake.add(element("AXTextField", title: "Search", subrole: "AXSearchField"), under: window)
        fake.add(element("AXTextField", title: "Title"), under: window)
        let got = rows(fake)
        #expect(got["Search"]?.subrole == "AXSearchField")
        #expect(got["Search"]?.inWeb == false)
        #expect(got["Title"]?.subrole == nil)
        #expect(got["Title"]?.inWeb == false)
        #expect(got["Doc"]?.subrole == "AXStandardWindow")
        #expect(got["Doc"]?.inWeb == false)
    }

    @Test func everythingUnderAWebAreaIsInWebAtAnyDepth() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        let web = fake.add(element("AXWebArea", title: "Page"), under: window)
        let group = fake.add(element("AXGroup"), under: web)
        let inner = fake.add(element("AXGroup"), under: group)
        fake.add(element("AXTextField", title: "Find", subrole: "AXSearchField"), under: inner)
        fake.add(element("AXTextField", title: "Outside"), under: window)
        let got = rows(fake)
        #expect(got["Page"]?.inWeb == true)
        #expect(got["Find"]?.inWeb == true)
        #expect(got["Find"]?.subrole == "AXSearchField")
        #expect(got["Outside"]?.inWeb == false)  // never leaks sideways
    }

    @Test(arguments: ["AX Web", "AXWeb-Area", "AXWébArea"])
    func anUnverifiableAncestorRoleGivesTheSubtreeNil(role: String) {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        let odd = fake.add(element(role, title: "Odd"), under: window)
        fake.add(element("AXTextField", title: "Below", subrole: "AXSearchField"), under: odd)
        fake.add(element("AXTextField", title: "Beside"), under: window)
        let got = rows(fake)
        #expect(got["Odd"]?.inWeb == nil)
        #expect(got["Below"]?.inWeb == nil)
        #expect(got["Beside"]?.inWeb == false)
    }

    @Test func aRealAXUnknownRoleIsVerifiedAndNotWeb() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        let unknown = fake.add(element("AXUnknown", title: "Unknown"), under: window)
        fake.add(element("AXTextField", title: "Below", subrole: "AXSearchField"), under: unknown)
        #expect(rows(fake)["Below"]?.inWeb == false)
    }

    @Test func trueWinsOverAnUnverifiableRoleInsideTheWeb() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        let web = fake.add(element("AXWebArea", title: "Page"), under: window)
        let odd = fake.add(element("AX Odd", title: "Odd"), under: web)
        fake.add(element("AXTextField", title: "Deep"), under: odd)
        #expect(rows(fake)["Deep"]?.inWeb == true)
    }

    @Test func aNonStringRoleSealsItsSubtree() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        let group = fake.add(element("AXGroup", title: "Numeric"), under: window)
        fake.update(group) { $0.raw[.role] = .number(1) }
        fake.add(element("AXTextField", title: "Hidden", subrole: "AXSearchField"), under: group)
        #expect(rows(fake)["Hidden"] == nil)
    }

    @Test func missingOrInvalidSubroleIsNil() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        let missing = fake.add(
            element("AXTextField", title: "Missing", subrole: "AXSearchField"), under: window)
        fake.inject(.missing, .subrole, at: missing)
        fake.add(element("AXTextField", title: "Spaced", subrole: "AX Search"), under: window)
        let numeric = fake.add(element("AXTextField", title: "Numeric"), under: window)
        fake.update(numeric) { $0.raw[.subrole] = .number(3) }
        let got = rows(fake)
        #expect(got["Missing"]?.subrole == nil)
        #expect(got["Spaced"]?.subrole == nil)
        #expect(got["Numeric"]?.subrole == nil)
    }

    @Test func aFailedOrOverCapSubroleReadIsSecureAndNil() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        let thrown = fake.add(
            element("AXTextField", title: "Thrown", subrole: "AXSearchField"), under: window)
        fake.inject(.throw, .subrole, at: thrown)
        fake.add(
            element("AXTextField", title: "Long", subrole: String(repeating: "A", count: 65)), under: window)
        let got = rows(fake)
        for name in ["Thrown", "Long"] {
            #expect(got[name]?.secure == true)
            #expect(got[name]?.subrole == nil)
        }
    }

    @Test func theFactsAreOnTheWireAndNotInTheFingerprint() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        fake.add(element("AXTextField", title: "Search", subrole: "AXSearchField"), under: window)
        let result = walk(fake)
        let elements = ObservationRows.elements(from: result.rows)
        let search = elements.first { $0.label == "Search" }
        #expect(search?.subrole == "AXSearchField")
        #expect(search?.inWeb == false)
        var plain = result.rows
        for index in plain.indices {
            plain[index].subrole = nil
            plain[index].inWeb = true
        }
        #expect(ObservationRows.elements(from: plain).map(\.fingerprint) == elements.map(\.fingerprint))
    }
}
