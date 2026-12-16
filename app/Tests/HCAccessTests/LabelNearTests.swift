import HCAccess
import HCAccessTestSupport
import Testing

extension HCAccessWalkTests {
    /// Walks one element in a window and returns its row.
    private func single(_ item: FakeAXBackend.Element) throws -> WalkRow {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        fake.add(item, under: window)
        let rows = walk(fake).rows
        #expect(rows.count == 2)
        return try #require(rows.last)
    }

    @Test func labelPrefersTitleThenDescriptionThenHelp() throws {
        #expect(try single(element("AXButton", title: "T", description: "D", help: "H")).label == "T")
        #expect(try single(element("AXButton", description: "D", help: "H")).label == "D")
        #expect(try single(element("AXButton", help: "H")).label == "H")
        #expect(try single(element("AXButton")).label == nil)
    }

    @Test func whitespaceOnlyLabelsFallThrough() throws {
        #expect(try single(element("AXButton", title: " \t\n ", description: "D")).label == "D")
        #expect(try single(element("AXButton", title: "  ", description: "", help: " H ")).label == "H")
        #expect(try single(element("AXButton", title: "   ", description: "\n", help: "\t")).label == nil)
        #expect(try single(element("AXButton", title: "  Save  ")).label == "Save")
    }

    @Test func unlabelledButtonGetsNearFromPrecedingStaticText() throws {
        let (fake, _) = groupOf([element("AXStaticText", value: .string("Volume")), element("AXButton")])
        #expect(walk(fake).rows.last?.near == "Volume")
    }

    @Test func staticTextTitleIsUsedWhenItsValueIsEmpty() throws {
        let (fake, _) = groupOf([
            element("AXStaticText", title: "Speed", value: .string(" ")), element("AXButton"),
        ])
        #expect(walk(fake).rows.last?.near == "Speed")
    }

    @Test func nearestPrecedingTextWins() throws {
        let (fake, _) = groupOf([
            element("AXStaticText", value: .string("First")),
            element("AXStaticText", value: .string("Second")),
            element("AXTextField"),
        ])
        #expect(walk(fake).rows.last?.near == "Second")
    }

    @Test func labelledSiblingGroupSuppliesNear() throws {
        let (fake, _) = groupOf([element("AXGroup", description: "Shipping"), element("AXCheckBox")])
        #expect(walk(fake).rows.last?.near == "Shipping")
    }

    @Test func firstChildFallsBackToParentLabel() throws {
        let (fake, _) = groupOf([element("AXButton")], groupLabel: "Toolbar")
        #expect(walk(fake).rows.last?.near == "Toolbar")
    }

    @Test func noSiblingTextAndNoParentLabelMeansNoNear() throws {
        let (fake, _) = groupOf([element("AXButton", title: "Other"), element("AXButton")])
        let rows = walk(fake).rows
        #expect(rows.last?.near == nil)
        #expect(rows.allSatisfy { $0.near == nil })
    }

    @Test func nonInteractiveRolesNeverGetNear() throws {
        let (fake, _) = groupOf([element("AXStaticText", value: .string("Caption")), element("AXImage")])
        #expect(walk(fake).rows.last?.near == nil)
    }

    @Test func everyPressableAndEditableRoleGetsNear() throws {
        let roles = [
            "AXButton", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXMenuItem",
            "AXLink",
            "AXDisclosureTriangle", "AXTextField", "AXTextArea", "AXSearchField", "AXComboBox",
        ]
        for role in roles {
            let (fake, _) = groupOf([element("AXStaticText", value: .string("Hint")), element(role)])
            #expect(walk(fake).rows.last?.near == "Hint", "\(role)")
        }
    }

    @Test func secureFieldBeforeUnlabelledElementNeverSuppliesNear() throws {
        let (fake, _) = groupOf([
            element("AXSecureTextField", title: "Code", value: .string("SENTINEL")), element("AXButton"),
        ])
        #expect(walk(fake).rows.last?.near == nil)
        let (subroleOnly, _) = groupOf(
            [
                element("AXStaticText", value: .string("Before")),
                element("AXTextField", subrole: "AXSecureTextField", value: .string("SENTINEL")),
                element("AXButton"),
            ], groupLabel: "Parent")
        #expect(walk(subroleOnly).rows.last?.near == "Before")
    }

    @Test func longSiblingTextIsCappedInNear() throws {
        let long = String(repeating: "a", count: 5_000)
        let (fake, _) = groupOf([element("AXStaticText", value: .string(long)), element("AXButton")])
        let rows = walk(fake).rows
        #expect(rows.last?.near?.unicodeScalars.count == 2_000)
        #expect(rows[rows.count - 2].value?.unicodeScalars.count == 2_000)
    }
}
