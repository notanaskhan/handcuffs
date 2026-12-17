import Foundation
import HCAccess
import HCAccessTestSupport
import Testing

/// F023 security review fixes: per-reference timeouts, cut roles fail closed, and a valid call timeout.
extension HCAccessBudgetTests {
    // MARK: HIGH: the timeout is per reference, never deduplicated by equality

    /// A fallback candidate that is off screen in one list and listed again under a later group arrives
    /// as a new (equal) reference; that reference must get its own timeout before it is read.
    @Test func reListedElementIsTimedThroughItsNewReference() {
        let list = ScrolledList(
            role: "AXList", count: 10, viewport: AXRect(x: 0, y: 0, width: 300, height: 60))
        let fake = list.fake
        let later = fake.add(element("AXGroup", title: "Later"), under: list.window)
        fake.link(list.rows[5], under: later)
        let result = walk(fake)
        #expect(fake.calls.contains(.read(list.rows[5], .role)))
        #expect(fake.untimedReads.isEmpty, "\(fake.untimedReads)")
        #expect(list.values(result) == ["r0", "r1", "r5"])
    }

    @Test(arguments: ["notes_like", "web_like"])
    func everyReferenceIsTimedBeforeItsFirstRead(_ tree: String) throws {
        let fake = try loadTree(tree)
        _ = walk(fake)
        #expect(fake.calls.count > 50)
        #expect(fake.untimedReads.isEmpty, "\(fake.untimedReads)")
    }

    @Test func fallbackCandidatesAreTimedBeforeTheirFrameRead() {
        let list = ScrolledList(
            role: "AXTable", count: 30, viewport: AXRect(x: 0, y: 0, width: 300, height: 300))
        _ = walk(list.fake)
        #expect(list.fake.untimedReads.isEmpty, "\(list.fake.untimedReads)")
    }

    // MARK: MEDIUM: a cut role or subrole fails closed (F024)

    static let padded = String(repeating: "\u{200B}", count: 4_001) + "AXSecureTextField"

    @Test(arguments: [true, false])
    func cutRoleOrSubroleIsSecure(_ inRole: Bool) throws {
        for honorsBound in [true, false] {
            let (fake, indices) = groupOf([
                element(
                    inRole ? Self.padded : "AXTextField", title: "Password",
                    subrole: inRole ? nil : Self.padded, value: .string("SENTINEL"))
            ])
            fake.honorsTextBound = honorsBound
            fake.update(indices[0]) { $0.valueSettable = true }
            let child = fake.add(element("AXStaticText", value: .string("SENTINEL-child")), under: indices[0])
            let result = walk(fake)
            let row = try #require(result.rows.last)
            #expect(row.secure, "role \(inRole) bound \(honorsBound)")
            #expect(row.value == nil)
            #expect(!row.flags.contains(.editable))
            #expect(!fake.requested(.value, at: indices[0]))
            #expect(!fake.readIndices.contains(child))
            #expect(result.secureChildrenSkipped == 1)
            #expect(result.rows.allSatisfy { !($0.value ?? "").contains("SENTINEL") })
        }
    }

    /// Re-check MEDIUM: the cut backs off a surrogate pair to 127 units, so "reached the cut" missed it.
    /// Validity decides instead: over 64 scalars or 64 UTF-16 units is unverifiable, so secure.
    static let surrogatePadded = String(repeating: "\u{200B}", count: 127) + "\u{1F600}" + "AXSecureTextField"

    /// A text field whose role or subrole is `text`; returns (is secure, value read, child read).
    private func probe(role text: String, inRole: Bool) throws -> (Bool, Bool, Bool) {
        let (fake, indices) = groupOf([
            element(
                inRole ? text : "AXTextField", title: "Password", subrole: inRole ? nil : text,
                value: .string("SENTINEL"))
        ])
        fake.update(indices[0]) { $0.valueSettable = true }
        let child = fake.add(element("AXStaticText", value: .string("SENTINEL-child")), under: indices[0])
        let row = try #require(walk(fake).rows.last)
        return (row.secure, fake.requested(.value, at: indices[0]), fake.readIndices.contains(child))
    }

    @Test(arguments: [true, false])
    func surrogateBackedOffCutIsSecure(_ inRole: Bool) throws {
        let (secure, valueRead, childRead) = try probe(role: Self.surrogatePadded, inRole: inRole)
        #expect(secure)
        #expect(!valueRead)
        #expect(!childRead)
    }

    @Test(arguments: [true, false])
    func roleValidityBoundaryIsSixtyFourUnits(_ inRole: Bool) throws {
        let letters64 = "AX" + String(repeating: "a", count: 62)
        let (atLimit, atLimitRead, _) = try probe(role: letters64, inRole: inRole)
        #expect(!atLimit)
        // In the subrole slot the AXTextField value is read; a 64-letter role is not a value-carrying role.
        #expect(atLimitRead == !inRole)
        for over in [
            letters64 + "b",  // 65 scalars
            String(repeating: "\u{1F600}", count: 33),  // 33 scalars, 66 UTF-16 units
            String(repeating: "\u{200B}", count: 65),  // 65 invisible scalars
        ] {
            let (secure, valueRead, childRead) = try probe(role: over, inRole: inRole)
            #expect(secure, "\(over.unicodeScalars.count) scalars")
            #expect(!valueRead)
            #expect(!childRead)
        }
    }

    @Test func roleAndSubroleUseASmallBound() {
        let (fake, _) = groupOf([element("AXButton", title: "B")])
        _ = walk(fake)
        let roleReads = fake.boundedReads.filter { $0.attr == .role || $0.attr == .subrole }
        #expect(!roleReads.isEmpty)
        #expect(roleReads.allSatisfy { $0.maxScalars == 64 })
        #expect(fake.boundedReads.filter { $0.attr == .title }.allSatisfy { $0.maxScalars == 2_000 })
    }

    @Test func ordinaryRolesAreUnaffected() throws {
        let (fake, indices) = groupOf([element("AXTextField", title: "Name", value: .string("v"))])
        let row = try #require(walk(fake).rows.last)
        #expect(!row.secure)
        #expect(row.value == "v")
        #expect(fake.requested(.value, at: indices[0]))
    }

    // MARK: LOW: a call timeout of 0 (the ~6 s default) or worse is never used

    @Test(arguments: [0.0, -1.0, Double.nan, Double.infinity, -Double.infinity])
    func invalidCallTimeoutFallsBackToTheDefault(_ bad: Double) {
        var limits = WalkLimits()
        limits.callTimeout = bad
        let fake = Self.buttons(1)
        _ = walk(fake, limits: limits)
        let seconds = fake.calls.compactMap { if case .setTimeout(_, let value) = $0 { value } else { nil } }
        #expect(!seconds.isEmpty)
        #expect(seconds.allSatisfy { $0 == 0.15 })
        #expect(limits.effectiveCallTimeout == 0.15)
    }

    @Test func validCallTimeoutIsUsedAsIs() {
        var limits = WalkLimits()
        limits.callTimeout = 0.05
        let fake = Self.buttons(1)
        _ = walk(fake, limits: limits)
        #expect(fake.calls.first == .setTimeout(FakeAXBackend.appIndex, 0.05))
    }

    // MARK: LOW: arrays are walked element by element, never converted whole

    @Test func realBackendNeverBridgesWholeArrays() throws {
        let name = "Real" + "AXBackend.swift"
        let text = try AccessPaths.read(AccessPaths.sources.appendingPathComponent(name))
        #expect(text.contains("CFArrayGetCount("))
        #expect(text.contains("CFArrayGetValueAtIndex("))
        #expect(!text.contains("as [AnyObject]"))
    }
}
