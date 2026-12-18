import FixtureKit
import Foundation
import Testing

/// Parses the ELEMENTS.md element table: `| id | role | subrole | label | kind |` rows whose id starts `fx.`.
func parseElementsTable(_ text: String) -> [FixtureElement] {
    text.split(separator: "\n").compactMap { line -> FixtureElement? in
        let cells = line.split(separator: "|", omittingEmptySubsequences: false)
            .map { $0.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: "`", with: "") }
        guard cells.count == 7, cells[1].hasPrefix("fx."), let kind = FixtureElement.Kind(rawValue: cells[5])
        else { return nil }
        let subrole = cells[3] == "-" ? nil : cells[3]
        return FixtureElement(id: cells[1], role: cells[2], subrole: subrole, label: cells[4], kind: kind)
    }
}

@Test func elementsDocMatchesCatalogBothWays() throws {
    let documented = parseElementsTable(try SourcePaths.read(SourcePaths.elementsDoc))
    #expect(!documented.isEmpty)
    for element in FixtureCatalog.elements {
        #expect(documented.contains(element), "ELEMENTS.md is missing or differs for \(element.id)")
    }
    for element in documented {
        #expect(FixtureCatalog.elements.contains(element), "catalog is missing or differs for \(element.id)")
    }
    #expect(documented.count == FixtureCatalog.elements.count)
}

@Test func idsAreUniqueAndPrefixed() {
    let ids = FixtureCatalog.elements.map(\.id)
    #expect(Set(ids).count == ids.count)
    #expect(ids.allSatisfy { $0.hasPrefix("fx.") })
    #expect(FixtureCatalog.elements.allSatisfy { !$0.label.isEmpty && $0.role.hasPrefix("AX") })
}

/// plan.md section 9: the controls the fixture app must have, pinned.
@Test func planSectionNineControlsAreCovered() {
    let pinned: [(String, String, FixtureElement.Kind)] = [
        ("fx.increment", "Increment", .button),
        ("fx.send", "Send", .button),
        ("fx.delete", "Delete", .button),
        ("fx.counter", "Counter", .staticText),
        ("fx.title", "Title", .textField),
        ("fx.notes", "Notes", .textArea),
        ("fx.password", "Password", .secureField),
        ("fx.rows", "Rows", .list),
        ("fx.size", "Size", .popUpButton),
        ("fx.web", "Web form", .webArea),
        ("fx.web.name", "Name", .webInput),
        ("fx.web.agree", "I agree", .webInput),
        ("fx.web.submit", "Submit", .webInput),
        ("fx.search", "Search", .searchField),  // F186
        ("fx.web.search", "Search", .webInput),  // F186
    ]
    for (id, label, kind) in pinned {
        let element = FixtureCatalog.elements.first { $0.id == id }
        #expect(element?.label == label, "\(id)")
        #expect(element?.kind == kind, "\(id)")
    }
}

@Test func expectedRolesFollowTheContract() {
    let byId = Dictionary(uniqueKeysWithValues: FixtureCatalog.elements.map { ($0.id, $0) })
    #expect(byId["fx.counter"]?.role == "AXStaticText")
    #expect(byId["fx.title"]?.role == "AXTextField")
    #expect(byId["fx.password"]?.role == "AXTextField")
    #expect(byId["fx.password"]?.subrole == "AXSecureTextField")
    #expect(byId["fx.notes"]?.role == "AXTextArea")
    #expect(byId["fx.size"]?.role == "AXPopUpButton")
    #expect(byId["fx.web"]?.role == "AXWebArea")
    #expect(byId["fx.search"]?.role == "AXTextField")  // F186: NSSearchField
    #expect(byId["fx.search"]?.subrole == "AXSearchField")
    #expect(byId["fx.web.search"]?.role == "AXTextField")  // F186: input type=search (Core-AAM 1.2)
    #expect(byId["fx.web.search"]?.subrole == "AXSearchField")
    #expect(["AXOutline", "AXTable"].contains(byId["fx.rows"]?.role ?? ""))
}

@Test func renameHasTwoCatalogLabels() {
    #expect(FixtureCatalog.rename.label == "Rename")
    #expect(FixtureCatalog.renamed.label == "Renamed")
    #expect(FixtureCatalog.elements.contains(FixtureCatalog.rename))
    #expect(FixtureCatalog.elements.contains(FixtureCatalog.renamed))
}

@Test func namedElementsAreTheWholeCatalog() {
    #expect(FixtureCatalog.named.map(\.1) == FixtureCatalog.elements)
    #expect(Set(FixtureCatalog.named.map(\.0)).count == FixtureCatalog.named.count)
}

@Test func rowElementsArePaddedAndStable() {
    let first = FixtureElement(id: "fx.row.0001", role: "AXRow", subrole: nil, label: "Row 0001", kind: .row)
    #expect(FixtureCatalog.row(1) == first)
    #expect(FixtureCatalog.row(1000).id == "fx.row.1000")
    #expect(FixtureCatalog.row(1000).label == "Row 1000")
}

@Test func printElementsJSONEqualsCatalog() throws {
    let data = try FixtureCatalog.elementsJSON()
    let decoded = try JSONDecoder().decode([FixtureElement].self, from: data)
    #expect(decoded == FixtureCatalog.elements)
}
