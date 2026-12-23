import HCAccess
import HCAccessTestSupport
import HCProtocol
import Testing

/// return-smart (protocol v1.13, ADR 0071): each row's search-landmark and toolbar ancestry (inherited like
/// `inWeb`, no new read) and a text row's suggestion-list structure (`autocomplete`: up to three short reads,
/// text rows only, never for secure rows).
extension HCAccessWalkTests {
    private func facts(_ fake: FakeAXBackend) -> [String: WalkRow] {
        Dictionary(
            walk(fake).rows.compactMap { row in row.label.map { ($0, row) } }, uniquingKeysWith: { a, _ in a }
        )
    }

    private func window(_ fake: FakeAXBackend) -> Int {
        fake.add(element("AXWindow", title: "Doc", subrole: "AXStandardWindow"))
    }

    @Test func aSearchLandmarkMarksItsSubtreeAtAnyDepthAndNothingBeside() {
        let fake = FakeAXBackend()
        let root = window(fake)
        let web = fake.add(element("AXWebArea", title: "Page"), under: root)
        let landmark = fake.add(element("AXGroup", subrole: "AXLandmarkSearch"), under: web)
        let inner = fake.add(element("AXGroup"), under: landmark)
        fake.add(element("AXComboBox", title: "Query"), under: inner)
        fake.add(element("AXTextArea", title: "Comment"), under: web)
        let got = facts(fake)
        #expect(got["Query"]?.inSearch == true)
        #expect(got["Comment"]?.inSearch == false)
        #expect(got["Page"]?.inSearch == false)
        #expect(got["Doc"]?.inSearch == false)
    }

    @Test func aToolbarMarksItsSubtreeOnly() {
        let fake = FakeAXBackend()
        let root = window(fake)
        let bar = fake.add(element("AXToolbar", title: "Bar"), under: root)
        let group = fake.add(element("AXGroup"), under: bar)
        fake.add(element("AXTextField", title: "Filter", subrole: "AXSearchField"), under: group)
        fake.add(element("AXTextField", title: "Body"), under: root)
        let got = facts(fake)
        #expect(got["Filter"]?.inToolbar == true)
        #expect(got["Bar"]?.inToolbar == true)
        #expect(got["Body"]?.inToolbar == false)
        #expect(got["Filter"]?.inSearch == false)
    }

    @Test func anUnverifiableAncestorRoleMakesBothFactsUnknown() {
        let fake = FakeAXBackend()
        let root = window(fake)
        let odd = fake.add(element("AX Odd", title: "Odd"), under: root)
        fake.add(element("AXTextField", title: "Below"), under: odd)
        fake.add(element("AXTextField", title: "Beside"), under: root)
        let got = facts(fake)
        #expect(got["Below"]?.inSearch == nil)
        #expect(got["Below"]?.inToolbar == nil)
        #expect(got["Beside"]?.inSearch == false)
        #expect(got["Beside"]?.inToolbar == false)
    }

    @Test func trueWinsOverAnUnverifiableRoleInsideALandmark() {
        let fake = FakeAXBackend()
        let root = window(fake)
        let landmark = fake.add(element("AXGroup", subrole: "AXLandmarkSearch"), under: root)
        let odd = fake.add(element("AX Odd", title: "Odd"), under: landmark)
        fake.add(element("AXTextField", title: "Deep"), under: odd)
        #expect(facts(fake)["Deep"]?.inSearch == true)
    }

    @Test(arguments: ["list", "both", "inline"])
    func anAutocompleteTokenIsTrue(token: String) {
        let fake = FakeAXBackend()
        let root = window(fake)
        let field = fake.add(element("AXComboBox", title: "Search"), under: root)
        fake.update(field) { $0.autocomplete = token }
        #expect(facts(fake)["Search"]?.autocomplete == true)
    }

    @Test func autocompleteNoneWithoutAPopupIsFalse() {
        let fake = FakeAXBackend()
        let root = window(fake)
        let field = fake.add(element("AXTextField", title: "Name"), under: root)
        fake.update(field) { $0.autocomplete = "none" }
        fake.add(element("AXTextArea", title: "Prompt"), under: root)
        let got = facts(fake)
        #expect(got["Name"]?.autocomplete == false)
        #expect(got["Prompt"]?.autocomplete == false)
    }

    @Test func aListboxPopupIsTrueAndAnyOtherPopupFalse() {
        let fake = FakeAXBackend()
        let root = window(fake)
        let box = fake.add(element("AXTextArea", title: "Ask"), under: root)
        fake.update(box) {
            $0.hasPopup = true
            $0.popupValue = "listbox"
        }
        let menu = fake.add(element("AXTextField", title: "Menu"), under: root)
        fake.update(menu) {
            $0.hasPopup = true
            $0.popupValue = "menu"
        }
        let numeric = fake.add(element("AXTextField", title: "Numeric"), under: root)
        fake.update(numeric) {
            $0.raw[.hasPopup] = .number(1)
            $0.popupValue = "listbox"
        }
        let got = facts(fake)
        #expect(got["Ask"]?.autocomplete == true)
        #expect(got["Menu"]?.autocomplete == false)
        #expect(got["Numeric"]?.autocomplete == true)
    }

    @Test(arguments: [AXAttr.autocompleteValue, .hasPopup, .popupValue])
    func aFailedReadIsUnknown(attr: AXAttr) {
        let fake = FakeAXBackend()
        let root = window(fake)
        let field = fake.add(element("AXTextField", title: "Field"), under: root)
        fake.update(field) {
            $0.hasPopup = true
            $0.popupValue = "listbox"
        }
        fake.inject(.throw, attr, at: field)
        #expect(facts(fake)["Field"]?.autocomplete == nil)
    }

    @Test func secureAndNonTextRowsReadNothingExtra() {
        let fake = FakeAXBackend()
        let root = window(fake)
        let secure = fake.add(
            element("AXTextField", title: "Password", subrole: "AXSecureTextField"), under: root)
        let button = fake.add(element("AXButton", title: "Go"), under: root)
        let got = facts(fake)
        #expect(got["Password"]?.autocomplete == nil)
        #expect(got["Go"]?.autocomplete == false)
        let extra: Set<AXAttr> = [.autocompleteValue, .hasPopup, .popupValue]
        #expect(!fake.requests.contains { [secure, button].contains($0.index) && extra.contains($0.attr) })
    }

    @Test func returnFactsAreOnTheWireAndNotInTheFingerprint() {
        let fake = FakeAXBackend()
        let root = window(fake)
        let landmark = fake.add(element("AXGroup", subrole: "AXLandmarkSearch"), under: root)
        let field = fake.add(element("AXComboBox", title: "Query"), under: landmark)
        fake.update(field) { $0.autocomplete = "list" }
        let result = walk(fake)
        let elements = ObservationRows.elements(from: result.rows)
        let query = elements.first { $0.label == "Query" }
        #expect(query?.inSearch == true)
        #expect(query?.inToolbar == false)
        #expect(query?.autocomplete == true)
        var plain = result.rows
        for index in plain.indices {
            plain[index].inSearch = nil
            plain[index].inToolbar = true
            plain[index].autocomplete = nil
        }
        #expect(ObservationRows.elements(from: plain).map(\.fingerprint) == elements.map(\.fingerprint))
    }
}
