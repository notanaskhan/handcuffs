import HCAccess
import HCAccessTestSupport
import Testing

/// F024: the fake's request log proves a secure node's value (and its subtree) is never requested.
extension HCAccessSecureTests {
    /// One way a node can be secure (or unverifiable).
    struct Variant: CustomStringConvertible, Sendable {
        let name: String
        let role: String
        var subrole: String?
        var faults: [AXAttr: FakeAXBackend.Fault] = [:]
        var raw: [AXAttr: AXAttrValue] = [:]
        /// Whether the variant still produces a row (role readable as a string).
        var emitsRow = true

        var description: String { name }
    }

    static let variants: [Variant] =
        baseVariants
        + HCAccessSecureTests.obfuscated.enumerated().map {
            Variant(name: "obfuscated subrole \($0.offset)", role: "AXTextField", subrole: $0.element)
        }

    static let baseVariants: [Variant] = [
        Variant(name: "role", role: "AXSecureTextField"),
        Variant(name: "subrole only", role: "AXTextField", subrole: "AXSecureTextField"),
        Variant(
            name: "role read throws", role: "AXSecureTextField", faults: [.role: .throw], emitsRow: false),
        Variant(name: "subrole read throws", role: "AXTextField", faults: [.subrole: .throw]),
        Variant(name: "subrole throws on button", role: "AXButton", faults: [.subrole: .throw]),
        Variant(
            name: "role missing, secure subrole", role: "AXTextField", subrole: "AXSecureTextField",
            faults: [.role: .missing], emitsRow: false),
        Variant(
            name: "role not a string, secure subrole", role: "AXTextField", subrole: "AXSecureTextField",
            raw: [.role: .number(7)], emitsRow: false),
        Variant(name: "subrole not a string", role: "AXTextField", raw: [.subrole: .bool(true)]),
        Variant(name: "subrole lowercase", role: "AXTextField", subrole: "axsecuretextfield"),
        Variant(name: "subrole leading space", role: "AXTextField", subrole: " AXSecureTextField"),
        Variant(name: "subrole trailing newline", role: "AXTextField", subrole: "AXSecureTextField\n"),
        Variant(name: "role uppercase", role: "AXSECURETEXTFIELD"),
        Variant(
            name: "role missing, plain subrole", role: "AXTextField", faults: [.role: .missing],
            emitsRow: false),
        Variant(
            name: "role not a string, no subrole", role: "AXTextField", raw: [.role: .bool(true)],
            emitsRow: false),
    ]

    /// Window > web area > group > [static "Before", variant (settable, SENTINEL value) > static child >
    /// static grandchild, unlabelled button]. Returns the backend, the variant node and its descendants.
    private func webTree(_ variant: Variant, label: String? = nil) -> (FakeAXBackend, Int, [Int]) {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow", title: "Sample"))
        let web = fake.add(element("AXWebArea", title: "Form"), under: window)
        let group = fake.add(element("AXGroup"), under: web)
        fake.add(element("AXStaticText", value: .string("Before")), under: group)
        let node = fake.add(
            element(variant.role, title: label, subrole: variant.subrole, value: .string("SENTINEL")),
            under: group)
        fake.update(node) {
            $0.valueSettable = true
            $0.faults = variant.faults
            $0.raw = variant.raw
        }
        let child = fake.add(element("AXStaticText", value: .string("SENTINEL-child")), under: node)
        let grandchild = fake.add(element("AXStaticText", value: .string("SENTINEL-grand")), under: child)
        fake.add(element("AXButton"), under: group)
        return (fake, node, [child, grandchild])
    }

    private func expectNoLeak(_ result: WalkResult) {
        for row in result.rows {
            for text in [row.label, row.value, row.near] {
                #expect(!(text ?? "").contains("SENTINEL"), "\(row.role)")
            }
        }
    }

    @Test(arguments: variants)
    func secureNodeValueAndSubtreeAreNeverRequested(_ variant: Variant) throws {
        let (fake, node, descendants) = webTree(variant)
        let result = walk(fake)
        #expect(!fake.requested(.value, at: node))
        #expect(!fake.requests.contains { descendants.contains($0.index) })
        #expect(result.secureChildrenSkipped == 1)
        expectNoLeak(result)
        // The button after it gets the text before the secure node, never anything from inside it.
        #expect(result.rows.last?.role == "AXButton")
        #expect(result.rows.last?.near == "Before")
        let secureRows = result.rows.filter(\.secure)
        #expect(secureRows.count == (variant.emitsRow ? 1 : 0))
        if let row = secureRows.first {
            #expect(row.role == variant.role)
            #expect(row.value == nil)
            #expect(row.near == nil)
            #expect(!row.flags.contains(.editable))
        }
    }

    @Test(arguments: variants.filter { $0.emitsRow })
    func secureFieldKeepsItsLabelButSuppliesNoNear(_ variant: Variant) throws {
        let (fake, _, _) = webTree(variant, label: "Password")
        let rows = walk(fake).rows
        let row = try #require(rows.first { $0.secure })
        #expect(row.label == "Password")
        #expect(row.near == nil)
        // The labelled secure field is not near text for the unlabelled button that follows it.
        #expect(rows.last?.near == "Before")
    }

    @Test func secureNestedUnderStructuralNodeWithSiblingsLeaksNoNear() throws {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        let outer = fake.add(element("AXGroup"), under: window)
        fake.add(element("AXStaticText", value: .string("Before")), under: outer)
        let inner = fake.add(element("AXGroup"), under: outer)
        let secure = fake.add(element("AXSecureTextField", value: .string("SENTINEL")), under: inner)
        let child = fake.add(element("AXStaticText", value: .string("SENTINEL-child")), under: secure)
        fake.add(element("AXButton"), under: inner)
        fake.add(element("AXButton"), under: outer)
        let result = walk(fake)
        expectNoLeak(result)
        #expect(
            result.rows.map(\.role) == [
                "AXWindow", "AXStaticText", "AXSecureTextField", "AXButton", "AXButton",
            ])
        #expect(result.rows[2].near == nil)
        #expect(result.rows.last?.near == "Before")
        #expect(!fake.requested(.value, at: secure))
        #expect(!fake.requests.contains { $0.index == child })
    }

    /// Case or whitespace variants of the secure role are secure: no value is read.
    @Test func secureRoleVariantsNeverHaveTheirValueRead() {
        for variant in ["axsecuretextfield", "AXSECURETEXTFIELD", " AXSecureTextField"] {
            let (fake, indices) = groupOf([element(variant, value: .string("SENTINEL"))])
            _ = walk(fake)
            #expect(!fake.requested(.value, at: indices[0]), "\(variant)")
        }
    }

    /// Evaluator (3845eff): a labelled static text or group whose subrole read throws is secure, so its
    /// label is never offered as near text; the following unlabelled button gets the parent's label.
    @Test(arguments: ["AXStaticText", "AXGroup"])
    func failedSubroleLabelIsNeverOfferedAsNear(_ role: String) throws {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow", title: "Main"))
        let labelled = fake.add(element(role, title: "SECRETLABEL"), under: window)
        fake.inject(.throw, .subrole, at: labelled)
        fake.add(element("AXButton"), under: window)
        let rows = walk(fake).rows
        let secure = try #require(rows.first { $0.secure })
        #expect(secure.label == "SECRETLABEL")
        #expect(rows.last?.role == "AXButton")
        #expect(rows.last?.near != "SECRETLABEL")
        #expect(rows.last?.near == "Main")
    }
}
