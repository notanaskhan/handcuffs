import HCAccess
import HCAccessTestSupport
import Testing

extension HCAccessWalkTests {
    @Test func notesLikeProducesThePinnedRows() throws {
        let result = walk(try loadTree("notes_like"))
        let expected: [WalkRow] = [
            // The window's own AXFocused is true, but the app's focused element is the editor (fix-focus-flag).
            WalkRow(role: "AXWindow", label: "Sample Notes", frame: frame(0, 0, 1200, 800)),
            WalkRow(role: "AXToolbar", frame: frame(0, 0, 1200, 52)),
            WalkRow(role: "AXButton", label: "New Note", frame: frame(612, 48, 28, 28), flags: [.enabled]),
            WalkRow(role: "AXButton", label: "Share note", frame: frame(650, 48, 28, 28), flags: [.enabled]),
            WalkRow(role: "AXGroup", label: "Formatting", frame: frame(700, 48, 100, 28)),
            WalkRow(role: "AXButton", near: "Formatting", frame: frame(700, 48, 28, 28), flags: [.enabled]),
            WalkRow(role: "AXButton", near: "Formatting", frame: frame(730, 48, 28, 28)),
            WalkRow(role: "AXOutline", label: "Folders", frame: frame(0, 52, 200, 748)),
            WalkRow(role: "AXRow", frame: frame(0, 52, 200, 30), flags: [.selected, .expanded]),
            WalkRow(role: "AXStaticText", value: "Recipes", frame: frame(8, 56, 150, 22)),
            WalkRow(role: "AXRow", frame: frame(0, 82, 200, 30)),
            WalkRow(role: "AXStaticText", value: "Ideas", frame: frame(8, 86, 150, 22)),
            WalkRow(role: "AXTable", label: "Notes list", frame: frame(200, 52, 300, 748)),
            WalkRow(role: "AXRow", frame: frame(200, 52, 300, 44), flags: [.selected]),
            WalkRow(role: "AXCell", frame: frame(200, 52, 300, 44)),
            WalkRow(role: "AXStaticText", value: "Sample list", frame: frame(208, 56, 280, 20)),
            WalkRow(
                role: "AXTextArea", value: "alpha\nbeta", frame: frame(700, 120, 600, 400),
                flags: [.enabled, .focused, .editable]),
            WalkRow(
                role: "AXCheckBox", label: "Pin", value: "1", frame: frame(10, 770, 60, 20), flags: [.enabled]
            ),
            WalkRow(
                role: "AXSlider", label: "Zoom", value: "3", frame: frame(80, 770, 100, 20), flags: [.enabled]
            ),
        ]
        #expect(result.rows.count == expected.count)
        for (index, (got, want)) in zip(result.rows, expected).enumerated() {
            // F025 identity fields (path, window origin, child text) are pinned in HCAccessFingerprintTests.
            var got = got
            got.axPath = []
            got.windowOrigin = nil
            got.windowTitle = nil
            got.childText = nil
            // F186: no web area and no subrole in this tree (pinned in SearchFactsTests).
            #expect(got.inWeb == false && got.subrole == nil, "row \(index)")
            #expect(got.windowDefaultButton == false, "row \(index)")  // F186 Rev 3: no default button
            got.inWeb = nil
            got.windowDefaultButton = nil
            // return-smart: no search landmark and no suggestion list here (toolbar ancestry: ReturnFactsTests)
            #expect(got.inSearch == false && got.autocomplete == false, "row \(index)")
            got.inSearch = nil
            got.inToolbar = nil
            got.autocomplete = nil
            // music-fixes: the root has no subrole, so it is a normal window (no longer a dialog)
            #expect(got.container == WalkContainer.none, "row \(index)")
            got.container = want.container
            #expect(got == want, "row \(index)")
        }
        #expect(result.errors == 0)
        #expect(!result.truncated)
    }

    @Test func structuralGroupsAreSkippedButChildrenKept() throws {
        let fake = try loadTree("notes_like")
        let roles = walk(fake).rows.map(\.role)
        #expect(!roles.contains("AXSplitGroup"))
        #expect(!roles.contains("AXScrollArea"))
        #expect(roles.contains("AXTextArea"))
        // The skipped containers were still visited: their children were requested.
        for id in ["split", "sidebar", "editorScroll"] {
            #expect(fake.requested(.children, at: try #require(fake.index(of: id))))
        }
    }

    @Test func valueIsNeverRequestedForRolesWithoutOne() throws {
        for tree in ["notes_like", "web_like"] {
            let fake = try loadTree(tree)
            _ = walk(fake)
            let carriers: Set<String> = [
                "AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "AXCheckBox", "AXRadioButton",
                "AXSlider", "AXStaticText",
            ]
            let valueReads = fake.requests.filter { $0.attr == .value }
            #expect(!valueReads.isEmpty)
            for request in valueReads {
                let role = fake.elements[request.index].role ?? ""
                #expect(carriers.contains(role), "\(tree): value requested for \(role)")
            }
        }
    }

    /// F186: the window and its scroll area are outside the web; the web area and every row under it are in it.
    @Test func webLikeRowsUnderTheWebAreaAreInWeb() throws {
        let rows = walk(try loadTree("web_like")).rows
        let start = try #require(rows.firstIndex { $0.role == "AXWebArea" })
        #expect(rows[..<start].allSatisfy { $0.inWeb == false })
        #expect(rows[start...].allSatisfy { $0.inWeb == true })
    }

    @Test func webLikeUnlabelledInputGetsNearFromStaticText() throws {
        let rows = walk(try loadTree("web_like")).rows
        let input = try #require(rows.first { $0.role == "AXTextField" })
        #expect(input.label == nil)
        #expect(input.near == "Email")
        #expect(input.value == "")
        #expect(input.flags == [.enabled, .editable])
    }

    @Test func webLikeIconButtonGetsParentGroupLabel() throws {
        let rows = walk(try loadTree("web_like")).rows
        let icon = try #require(rows.last)
        #expect(icon.role == "AXButton")
        #expect(icon.label == nil)
        #expect(icon.near == "Share")
    }

    @Test func webLikeLabelledElementsNeverGetNear() throws {
        let rows = walk(try loadTree("web_like")).rows
        let labelled = rows.filter { $0.label != nil }
        #expect(
            labelled.map(\.label) == [
                "Sample Page", "Sample Form", "Home", "About", "Sign up", "Submit", "Share",
            ])
        #expect(labelled.allSatisfy { $0.near == nil })
    }

    @Test func webLikeSecureFieldIsRedactedAndNotEditable() throws {
        let fake = try loadTree("web_like")
        let rows = walk(fake).rows
        let secure = try #require(rows.first { $0.role == "AXSecureTextField" })
        #expect(secure.value == nil)
        #expect(secure.secure)
        // F024 Rev 2 item 3: secure rows never receive near (F022 gave this one "Passcode").
        #expect(secure.near == nil)
        #expect(!secure.flags.contains(.editable))
        #expect(!fake.requested(.value, at: try #require(fake.index(of: "code"))))
        #expect(rows.filter(\.secure).count == 1)
    }
}
