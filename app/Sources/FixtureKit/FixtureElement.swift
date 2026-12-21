import Foundation

/// One known control in the fixture app. `role`/`subrole` are the expected AX values (confirmed live in F029).
public struct FixtureElement: Codable, Equatable, Hashable, Sendable {
    public enum Kind: String, Codable, Sendable, CaseIterable {
        case button, staticText, textField, secureField, textArea, popUpButton, list, row, webArea, webInput
        case menuItem, searchField
    }

    /// The accessibility identifier (`fx.*`). For `webInput` it is the HTML `id` in form.html.
    public let id: String
    public let role: String
    public let subrole: String?
    public let label: String
    public let kind: Kind

    public init(id: String, role: String, subrole: String? = nil, label: String, kind: Kind) {
        self.id = id
        self.role = role
        self.subrole = subrole
        self.label = label
        self.kind = kind
    }
}
