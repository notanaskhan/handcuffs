import HCAccess
import HCAccessTestSupport
import Testing

extension HCAccessWalkTests {
    @Test func secureRoleValueIsNilAndNeverRequested() throws {
        let (fake, indices) = groupOf([
            element(
                "AXSecureTextField", value: .string("SENTINEL"),
                frame: AXRect(x: 1, y: 2, width: 3, height: 4))
        ])
        fake.update(indices[0]) { $0.valueSettable = true }
        let row = try #require(walk(fake).rows.last)
        #expect(row.role == "AXSecureTextField")
        #expect(row.value == nil)
        #expect(row.secure)
        #expect(!row.flags.contains(.editable))
        #expect(row.frame == frame(1, 2, 3, 4))
        #expect(!fake.requested(.value, at: indices[0]))
    }

    @Test func secureSubroleOnlyValueIsNilAndNeverRequested() throws {
        let (fake, indices) = groupOf([
            element("AXTextField", subrole: "AXSecureTextField", value: .string("SENTINEL"))
        ])
        fake.update(indices[0]) { $0.valueSettable = true }
        let row = try #require(walk(fake).rows.last)
        #expect(row.role == "AXTextField")
        #expect(row.value == nil)
        #expect(row.secure)
        #expect(!row.flags.contains(.editable))
        #expect(!fake.requested(.value, at: indices[0]))
    }

    @Test func roleAndSubroleAreReadBeforeValue() throws {
        let (fake, indices) = groupOf([element("AXTextField", value: .string("plain"))])
        _ = walk(fake)
        let attrs = fake.requests.filter { $0.index == indices[0] }.map(\.attr)
        let role = try #require(attrs.firstIndex(of: .role))
        let subrole = try #require(attrs.firstIndex(of: .subrole))
        let value = try #require(attrs.firstIndex(of: .value))
        #expect(role < value && subrole < value)
    }

    @Test func secureFailsClosedWhenSubroleReadThrows() throws {
        let (fake, indices) = groupOf([element("AXTextField", value: .string("SENTINEL"))])
        fake.inject(.throw, .subrole, at: indices[0])
        fake.update(indices[0]) { $0.valueSettable = true }
        let result = walk(fake)
        let row = try #require(result.rows.last)
        #expect(row.role == "AXTextField")
        #expect(row.value == nil)
        #expect(row.secure)
        #expect(!row.flags.contains(.editable))
        #expect(!fake.requested(.value, at: indices[0]))
        #expect(result.errors == 1)
    }

    @Test func secureFailsClosedWhenRoleReadThrows() throws {
        let (fake, indices) = groupOf([element("AXSecureTextField", value: .string("SENTINEL"))])
        fake.inject(.throw, .role, at: indices[0])
        let result = walk(fake)
        #expect(!result.rows.contains { $0.value == "SENTINEL" })
        #expect(!fake.requested(.value, at: indices[0]))
        #expect(result.errors == 1)
    }

    @Test func secureChildUnderRoleFailedParentStaysRedacted() throws {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        let parent = fake.add(element("AXGroup", description: "Login"), under: window)
        fake.inject(.throw, .role, at: parent)
        let child = fake.add(element("AXSecureTextField", value: .string("SENTINEL")), under: parent)
        let result = walk(fake)
        // The role-failed parent's subtree is sealed, so the secure child is never even visited.
        #expect(result.rows.map(\.role) == ["AXWindow"])
        #expect(!result.rows.contains { $0.value == "SENTINEL" })
        #expect(!fake.requests.contains { $0.index == child })
        #expect(result.secureChildrenSkipped == 1)
        #expect(result.errors == 1)
    }

    @Test func nonSecureRowsAreNotSecure() throws {
        let rows = walk(try loadTree("notes_like")).rows
        #expect(rows.allSatisfy { !$0.secure })
    }

    @Test func valuesBecomeStringsByRole() throws {
        let cases: [(String, AXAttrValue, String?)] = [
            ("AXCheckBox", .bool(true), "1"), ("AXCheckBox", .number(0), "0"),
            ("AXRadioButton", .bool(false), "0"),
            ("AXRadioButton", .number(1), "1"), ("AXCheckBox", .number(2), nil),
            ("AXCheckBox", .string("on"), nil),
            ("AXSlider", .number(42.9), "42"), ("AXSlider", .number(-3.5), "-3"),
            ("AXSlider", .number(.nan), nil),
            ("AXSlider", .number(1e12), "1000000"), ("AXSlider", .string("5"), nil),
            ("AXTextField", .string("hi"), "hi"), ("AXTextField", .number(3), nil),
            ("AXComboBox", .bool(true), nil),
            ("AXStaticText", .string(" spaced "), " spaced "), ("AXTextArea", .missing, nil),
        ]
        for (role, value, want) in cases {
            let (fake, _) = groupOf([element(role, value: value)])
            #expect(walk(fake).rows.last?.value == want, "\(role) \(value)")
        }
    }
}
