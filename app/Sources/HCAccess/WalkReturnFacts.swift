import Foundation

/// return-smart (protocol v1.14, ADR 0072): a text row's suggestion-list structure, the one fact behind the
/// `autocomplete` key. Read only for non-secure text rows (`AXRoles.text`), each read budgeted like any other:
/// `AXAutocompleteValue` first (`list`, `both` or `inline`: true); otherwise `AXHasPopup`, and only when that
/// is true, `AXPopupValue` (`listbox`: true). Probed read-only on Chrome (2026-12-23): the omnibox reports
/// `AXAutocompleteValue` `both`; the new-tab "Ask Google" box (an `AXTextArea`) reports `AXHasPopup` 1 with
/// `AXPopupValue` `listbox`; a chat prompt box reports neither. Short tokens only, never user text.
extension WalkSession {
    /// nil for secure rows (any role) or any failed read, false for other non-text rows.
    mutating func readAutocomplete(_ node: AXNode, role: String, secure: Bool) -> Bool? {
        guard !secure else { return nil }
        guard AXRoles.text.contains(role) else { return false }
        guard let complete = read(node, .autocompleteValue, maxScalars: 16) else { return nil }
        if case .string(let token) = complete, AXRoles.autocompleteTokens.contains(token) { return true }
        guard let popup = read(node, .hasPopup) else { return nil }
        switch popup {
        case .bool(true), .number(1): break
        default: return false
        }
        guard let kind = read(node, .popupValue, maxScalars: 16) else { return nil }
        return kind == .string("listbox")
    }
}
