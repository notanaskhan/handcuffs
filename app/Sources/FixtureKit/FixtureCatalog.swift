import Foundation

/// The single source of the fixture app's identifiers and labels. Views read from here; ELEMENTS.md mirrors it.
public enum FixtureCatalog {
    public static let increment = FixtureElement(
        id: "fx.increment", role: "AXButton", label: "Increment", kind: .button)
    public static let counter = FixtureElement(
        id: "fx.counter", role: "AXStaticText", label: "Counter", kind: .staticText)
    public static let send = FixtureElement(id: "fx.send", role: "AXButton", label: "Send", kind: .button)
    public static let delete = FixtureElement(
        id: "fx.delete", role: "AXButton", label: "Delete", kind: .button)
    public static let rename = FixtureElement(
        id: "fx.rename", role: "AXButton", label: "Rename", kind: .button)
    public static let renamed = FixtureElement(
        id: "fx.rename.renamed", role: "AXButton", label: "Renamed", kind: .button)
    public static let status = FixtureElement(
        id: "fx.status", role: "AXStaticText", label: "Status", kind: .staticText)
    public static let title = FixtureElement(
        id: "fx.title", role: "AXTextField", label: "Title", kind: .textField)
    public static let password = FixtureElement(
        id: "fx.password", role: "AXTextField", subrole: "AXSecureTextField", label: "Password",
        kind: .secureField)
    /// F186: an `NSSearchField` (AXTextField with subrole AXSearchField, kAXSearchFieldSubrole).
    public static let search = FixtureElement(
        id: "fx.search", role: "AXTextField", subrole: "AXSearchField", label: "Search", kind: .searchField)
    public static let notes = FixtureElement(
        id: "fx.notes", role: "AXTextArea", label: "Notes", kind: .textArea)
    public static let size = FixtureElement(
        id: "fx.size", role: "AXPopUpButton", label: "Size", kind: .popUpButton)
    public static let rows = FixtureElement(id: "fx.rows", role: "AXOutline", label: "Rows", kind: .list)
    public static let web = FixtureElement(id: "fx.web", role: "AXWebArea", label: "Web form", kind: .webArea)
    public static let webName = FixtureElement(
        id: "fx.web.name", role: "AXTextField", label: "Name", kind: .webInput)
    public static let webAgree = FixtureElement(
        id: "fx.web.agree", role: "AXCheckBox", label: "I agree", kind: .webInput)
    /// F186: `input type=search` inside the form (Core-AAM 1.2: AXTextField / AXSearchField).
    public static let webSearch = FixtureElement(
        id: "fx.web.search", role: "AXTextField", subrole: "AXSearchField", label: "Search", kind: .webInput)
    public static let webSubmit = FixtureElement(
        id: "fx.web.submit", role: "AXButton", label: "Submit", kind: .webInput)
    /// F186 Rev 3 (`--pay-window`): a search field in a window whose default button is "Pay".
    public static let paySearch = FixtureElement(
        id: "fx.pay.search", role: "AXTextField", subrole: "AXSearchField", label: "Pay search",
        kind: .searchField)
    public static let payButton = FixtureElement(
        id: "fx.pay.button", role: "AXButton", label: "Pay", kind: .button)
    /// F186 Rev 4 (`--buy-window`): a search field in a SwiftUI window whose `.defaultAction` is "Buy".
    public static let buySearch = FixtureElement(
        id: "fx.buy.search", role: "AXTextField", subrole: "AXSearchField", label: "Buy search",
        kind: .searchField)
    public static let buyButton = FixtureElement(
        id: "fx.buy.button", role: "AXButton", label: "Buy", kind: .button)
    /// F186 Rev 4 (`--search-window`): a search field in a pure AppKit window with no default button.
    public static let plainSearch = FixtureElement(
        id: "fx.plain.search", role: "AXTextField", subrole: "AXSearchField", label: "Plain search",
        kind: .searchField)
    public static let addRow = FixtureElement(
        id: "fx.menu.addRow", role: "AXMenuItem", label: "Add row", kind: .menuItem)

    /// Every element with the property name views use, in ELEMENTS.md order.
    public static let named: [(String, FixtureElement)] = [
        ("increment", increment), ("counter", counter), ("send", send), ("delete", delete),
        ("rename", rename), ("renamed", renamed), ("status", status), ("title", title),
        ("password", password), ("search", search), ("notes", notes), ("size", size), ("rows", rows),
        ("web", web),
        ("webName", webName), ("webAgree", webAgree), ("webSearch", webSearch), ("webSubmit", webSubmit),
        ("paySearch", paySearch), ("payButton", payButton), ("buySearch", buySearch),
        ("plainSearch", plainSearch),
        ("buyButton", buyButton), ("addRow", addRow),
    ]

    public static let elements: [FixtureElement] = named.map(\.1)

    /// Row `number` of the Rows list: `fx.row.0001` / "Row 0001". Rows are made up and numbered from 1.
    public static func row(_ number: Int) -> FixtureElement {
        let padded = String(format: "%04d", number)
        return FixtureElement(id: "fx.row.\(padded)", role: "AXRow", label: "Row \(padded)", kind: .row)
    }

    /// The catalog as JSON, printed by `FixtureApp --print-elements`.
    public static func elementsJSON() throws -> Data {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        return try encoder.encode(elements)
    }
}
