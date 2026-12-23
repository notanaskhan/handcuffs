import Foundation
import HCAccess
import Testing

/// vision-p2 (ADR 0076): the hit-test's Return facts follow the observation walk's rules.
struct HitAncestryTests {
    private let none: (AXAttr) -> AXAttrValue? = { _ in .missing }

    @Test func aWebSearchComboUnderALandmarkInAStandardWindow() {
        let chain = [
            AncestorReads(role: "AXComboBox", subrole: .missing),
            AncestorReads(role: "AXGroup", subrole: .string("AXLandmarkSearch")),
            AncestorReads(role: "AXWebArea", subrole: .missing),
            AncestorReads(role: "AXWindow", subrole: .string("AXStandardWindow"), defaultButton: .missing),
        ]
        let read: (AXAttr) -> AXAttrValue? = { $0 == .autocompleteValue ? .string("list") : .missing }
        let facts = HitAncestry.facts(chain: chain, secure: false, read: read)
        #expect(
            facts
                == HitAncestryFacts(
                    inWeb: true, container: WalkContainer.none, inSearch: true, inToolbar: false,
                    defaultButton: false, autocomplete: true))
    }

    @Test func aToolbarFieldInASheetWithADefaultButton() {
        let chain = [
            AncestorReads(role: "AXTextField", subrole: .missing),
            AncestorReads(role: "AXToolbar", subrole: .missing),
            AncestorReads(role: "AXSheet", subrole: .missing),
            AncestorReads(role: "AXWindow", subrole: .string("AXStandardWindow"), defaultButton: .nodes([])),
        ]
        let facts = HitAncestry.facts(chain: chain, secure: false, read: none)
        #expect(facts.container == .sheet && facts.inToolbar == true && facts.inWeb == false)
        #expect(facts.defaultButton == nil)  // an empty element list isn't a button: unknown
        #expect(facts.autocomplete == false)
    }

    @Test func aChainThatNeverReachedItsWindowIsUnknown() {
        let chain = [
            AncestorReads(role: "AXTextField", subrole: .missing),
            AncestorReads(role: "AXGroup", subrole: nil),
        ]
        let facts = HitAncestry.facts(chain: chain, secure: false, read: { _ in nil })
        #expect(facts.container == nil && facts.defaultButton == nil)
        #expect(facts.inWeb == nil && facts.inSearch == nil && facts.inToolbar == nil)
        #expect(facts.autocomplete == nil)  // the read failed
    }

    @Test func aDialogWindowAndASecureField() {
        let chain = [
            AncestorReads(role: "AXSecureTextField", subrole: .missing),
            AncestorReads(role: "AXWindow", subrole: .string("AXDialog"), defaultButton: .missing),
        ]
        let facts = HitAncestry.facts(chain: chain, secure: true, read: none)
        #expect(facts.container == .dialog && facts.autocomplete == nil)
    }
}
