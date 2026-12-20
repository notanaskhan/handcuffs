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
            plain[index].windowDefaultButton = true
        }
        #expect(ObservationRows.elements(from: plain).map(\.fingerprint) == elements.map(\.fingerprint))
    }

    // MARK: Rev 3 (security review MEDIUM): a window's default button fires on Return before the field

    @Test func aWindowDefaultButtonMarksEveryRowInThatWindow() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        fake.add(element("AXTextField", title: "Search", subrole: "AXSearchField"), under: window)
        let pay = fake.add(element("AXButton", title: "Pay"), under: window)
        fake.update(window) { $0.defaultButton = pay }
        let other = fake.add(element("AXWindow", title: "Other", subrole: "AXStandardWindow"))
        fake.add(element("AXTextField", title: "Elsewhere", subrole: "AXSearchField"), under: other)
        let result = walk(fake)
        let got = rows(fake)
        #expect(got["Search"]?.windowDefaultButton == true)
        #expect(got["Pay"]?.windowDefaultButton == true)
        #expect(got["Doc"]?.windowDefaultButton == true)
        #expect(got["Elsewhere"]?.windowDefaultButton == false)
        let wire = ObservationRows.elements(from: result.rows).first { $0.label == "Search" }
        #expect(wire?.windowDefaultButton == true)
    }

    @Test func noDefaultButtonIsFalse() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        fake.add(element("AXTextField", title: "Search", subrole: "AXSearchField"), under: window)
        #expect(rows(fake)["Search"]?.windowDefaultButton == false)
    }

    @Test func anUnreadableDefaultButtonIsUnknown() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        fake.add(element("AXTextField", title: "Search", subrole: "AXSearchField"), under: window)
        fake.inject(.throw, .defaultButton, at: window)
        #expect(rows(fake)["Search"]?.windowDefaultButton == nil)
    }

    @Test func aNonElementDefaultButtonValueIsUnknown() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        fake.add(element("AXTextField", title: "Search", subrole: "AXSearchField"), under: window)
        fake.update(window) { $0.raw[.defaultButton] = .string("Pay") }
        #expect(rows(fake)["Search"]?.windowDefaultButton == nil)
    }

    // MARK: Rev 4 (security re-review MEDIUM): SwiftUI's .defaultAction doesn't show up as AXDefaultButton

    /// Probed read-only on FixtureApp --buy-window (macOS 27.2.1): the SwiftUI content is an `AXGroup` with
    /// subrole `AXHostingView`, and the window's AXDefaultButton is missing although Buy is `.defaultAction`.
    @Test func aSwiftUIHostedWindowIsUnknownEvenWithoutADefaultButton() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        let host = fake.add(element("AXGroup", subrole: "AXHostingView"), under: window)
        fake.add(element("AXTextField", title: "Search", subrole: "AXSearchField"), under: host)
        fake.add(element("AXButton", title: "Buy"), under: host)
        let other = fake.add(element("AXWindow", title: "Plain", subrole: "AXStandardWindow"))
        fake.add(element("AXTextField", title: "Elsewhere", subrole: "AXSearchField"), under: other)
        let got = rows(fake)
        #expect(got["Doc"]?.windowDefaultButton == nil)
        #expect(got["Search"]?.windowDefaultButton == nil)
        #expect(got["Buy"]?.windowDefaultButton == nil)
        #expect(got["Elsewhere"]?.windowDefaultButton == false)  // never leaks to another window
    }

    @Test func aHostingViewAfterTheFieldStillMarksTheWholeWindow() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        fake.add(element("AXTextField", title: "Search", subrole: "AXSearchField"), under: window)
        let box = fake.add(element("AXGroup", title: "Box"), under: window)
        fake.add(element("AXGroup", subrole: "AXHostingView"), under: box)
        #expect(rows(fake)["Search"]?.windowDefaultButton == nil)
    }

    @Test func aWalkThatStopsInsideAWindowLeavesItUnknown() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        fake.add(element("AXTextField", title: "Search", subrole: "AXSearchField"), under: window)
        for index in 0..<5 { fake.add(element("AXButton", title: "B\(index)"), under: window) }
        var limits = WalkLimits()
        limits.maxRows = 3
        let result = walk(fake, limits: limits)
        #expect(result.truncated)
        #expect(result.rows.allSatisfy { $0.windowDefaultButton == nil })
    }

    @Test func theDefaultButtonIsReadOncePerWindowOnly() {
        let fake = FakeAXBackend()
        let window = standardWindow(fake)
        let group = fake.add(element("AXGroup", title: "Box"), under: window)
        fake.add(element("AXTextField", title: "Search", subrole: "AXSearchField"), under: group)
        _ = walk(fake)
        let reads = fake.requests.filter { $0.attr == .defaultButton }
        #expect(reads.map(\.index) == [window])
    }
}
