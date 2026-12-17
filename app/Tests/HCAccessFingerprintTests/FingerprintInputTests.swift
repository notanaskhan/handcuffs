import HCAccess
import Testing

/// F025 phase A: building `FingerprintInput` (path steps, window-relative frames, content rule) and `GenCounter`.
extension HCAccessFingerprintTests {
    /// Fingerprint of the sibling at `position` among `roles`, as the only path step.
    func siblingFingerprint(_ position: Int, among roles: [String?], label: String = "Item") -> String {
        let step = AXPathStep.step(at: position, among: roles)
        return Fingerprint.make(
            FingerprintInput(
                role: roles[position] ?? "AXUnknown", label: label, frame: nil, content: nil, path: [step]))
    }

    // MARK: Path

    @Test func pathIndexCountsOnlySameRoleSiblings() {
        let roles: [String?] = ["AXButton", "AXStaticText", "AXButton", "AXButton"]
        #expect(AXPathStep.step(at: 0, among: roles) == AXPathStep(role: "AXButton", index: 0))
        #expect(AXPathStep.step(at: 1, among: roles) == AXPathStep(role: "AXStaticText", index: 0))
        #expect(AXPathStep.step(at: 3, among: roles) == AXPathStep(role: "AXButton", index: 2))
    }

    @Test func unknownRolesCountUnderTheSentinel() {
        // nil: the walk never learned the role. "" was read as a string: it is the wire role AXUnknown.
        let roles: [String?] = [nil, "AXButton", "", nil, "A#1"]
        #expect(AXPathStep.unknownRole == "?")
        #expect(AXPathStep.step(at: 0, among: roles) == AXPathStep(role: "?", index: 0))
        #expect(AXPathStep.step(at: 2, among: roles) == AXPathStep(role: "AXUnknown", index: 0))
        #expect(AXPathStep.step(at: 3, among: roles) == AXPathStep(role: "?", index: 1))
        #expect(AXPathStep.step(at: 4, among: roles) == AXPathStep(role: "AXUnknown", index: 1))
        #expect(AXPathStep.step(at: 1, among: roles) == AXPathStep(role: "AXButton", index: 0))
    }

    @Test func pathCounterIsWhatTheWalkerAndStepShare() {
        var counter = AXPathCounter()
        #expect(counter.step(for: nil) == AXPathStep(role: "?", index: 0))
        counter.count(nil)
        counter.count("AXButton")
        #expect(counter.step(for: nil) == AXPathStep(role: "?", index: 1))
        #expect(counter.step(for: "AXButton") == AXPathStep(role: "AXButton", index: 1))
        counter.count("")
        #expect(counter.step(for: "AXGroup/x") == AXPathStep(role: "AXUnknown", index: 1))
    }

    @Test func insertingADifferentRoleSiblingKeepsTheFingerprint() {
        let before = siblingFingerprint(1, among: ["AXButton", "AXButton"])
        let after = siblingFingerprint(2, among: ["AXButton", "AXStaticText", "AXButton"])
        let unknown = siblingFingerprint(2, among: ["AXButton", nil, "AXButton"])
        #expect(before == after)
        #expect(before == unknown)
    }

    @Test func insertingASameRoleSiblingBeforeChangesTheFingerprint() {
        let before = siblingFingerprint(1, among: ["AXButton", "AXButton"])
        let after = siblingFingerprint(2, among: ["AXButton", "AXButton", "AXButton"])
        #expect(before != after)
    }

    @Test func insertingASameRoleSiblingAfterKeepsTheFingerprint() {
        let before = siblingFingerprint(1, among: ["AXButton", "AXButton"])
        let after = siblingFingerprint(1, among: ["AXButton", "AXButton", "AXButton"])
        #expect(before == after)
    }

    @Test func pathExcludesTheWindowSoRaisingAnotherWindowKeepsIt() {
        // The path starts at the window's first child; a window's z-order never enters it.
        let steps = [AXPathStep(role: "AXGroup", index: 0), AXPathStep(role: "AXButton", index: 1)]
        let input = FingerprintInput(
            role: "AXButton", label: "Save", frame: WalkFrame(x: 10, y: 10, w: 80, h: 24), content: nil,
            path: steps)
        let canonical = String(decoding: Fingerprint.canonical(input), as: UTF8.self)
        #expect(!canonical.contains("AXWindow"))
        #expect(canonical.hasSuffix("AXGroup#0/AXButton#1"))
    }

    // MARK: Window-relative frames

    @Test func windowRelativeFrameSubtractsTheWindowOrigin() {
        let frame = WalkFrame(x: 712, y: 160, w: 80, h: 24)
        #expect(
            FingerprintInput.windowRelative(frame, windowX: 700, windowY: 120)
                == WalkFrame(x: 12, y: 40, w: 80, h: 24))
        #expect(
            FingerprintInput.windowRelative(frame, windowX: 800, windowY: 200)
                == WalkFrame(x: -88, y: -40, w: 80, h: 24))
    }

    @Test func movingTheWindowKeepsTheFingerprint() {
        func fingerprint(windowX: Int, windowY: Int) -> String {
            let screen = WalkFrame(x: windowX + 37, y: windowY + 90, w: 80, h: 24)
            let relative = FingerprintInput.windowRelative(screen, windowX: windowX, windowY: windowY)
            return Fingerprint.make(
                FingerprintInput(
                    role: "AXButton", label: "Save", frame: relative, content: nil,
                    path: [AXPathStep(role: "AXButton", index: 0)]))
        }
        let base = fingerprint(windowX: 700, windowY: 120)
        #expect(fingerprint(windowX: 13, windowY: 5) == base)
        #expect(fingerprint(windowX: -1_500, windowY: 900) == base)
    }

    @Test func windowRelativeFrameIsClamped() {
        let far = FingerprintInput.windowRelative(
            WalkFrame(x: -1_000_000, y: 1_000_000, w: 5, h: 5), windowX: 1_000_000, windowY: -1_000_000)
        #expect(far == WalkFrame(x: -1_000_000, y: 1_000_000, w: 5, h: 5))
    }

    // MARK: Content rule

    @Test func nonEditableValueIsTheContent() {
        let content = FingerprintInput.contentInput(
            role: "AXStaticText", label: nil, value: "Alice", near: "Name", childText: nil, editable: false,
            secure: false)
        #expect(content == "Alice")
    }

    @Test func unlabelledRowWithoutValueTakesNearText() {
        let content = FingerprintInput.contentInput(
            role: "AXImage", label: nil, value: nil, near: "Avatar", childText: nil, editable: false,
            secure: false)
        #expect(content == "Avatar")
        let labelled = FingerprintInput.contentInput(
            role: "AXImage", label: "Logo", value: nil, near: "Avatar", childText: nil, editable: false,
            secure: false)
        #expect(labelled == nil)
    }

    @Test func unlabelledRowOrCellWithoutValueTakesFirstChildText() {
        for role in ["AXRow", "AXCell"] {
            let content = FingerprintInput.contentInput(
                role: role, label: nil, value: nil, near: "Header", childText: "Invoice 42",
                editable: false, secure: false)
            #expect(content == "Invoice 42")
        }
        let button = FingerprintInput.contentInput(
            role: "AXButton", label: nil, value: nil, near: "Header", childText: "Invoice 42",
            editable: false, secure: false)
        #expect(button == "Header")
    }

    @Test func editableOrSecureRowsHaveNoContentEvenUnlabelled() {
        for (editable, secure) in [(true, false), (false, true), (true, true)] {
            let content = FingerprintInput.contentInput(
                role: "AXCell", label: nil, value: "SENTINEL", near: "SENTINEL", childText: "SENTINEL",
                editable: editable, secure: secure)
            #expect(content == nil)
        }
    }

    @Test func typingIntoAnEditableFieldKeepsTheFingerprint() {
        func fingerprint(_ typed: String) -> String {
            Fingerprint.make(
                FingerprintInput.row(
                    role: "AXTextField", label: nil, value: typed, near: "Name", childText: nil,
                    frame: WalkFrame(x: 10, y: 10, w: 200, h: 24),
                    path: [AXPathStep(role: "AXTextField", index: 0)],
                    editable: true, secure: false))
        }
        #expect(fingerprint("") == fingerprint("hello world"))
    }

    @Test func secureValueChangeKeepsTheFingerprintAndNeverEntersIt() {
        func input(_ secret: String) -> FingerprintInput {
            FingerprintInput.row(
                role: "AXTextField", label: "Password", value: secret, near: secret, childText: secret,
                frame: WalkFrame(x: 10, y: 10, w: 200, h: 24),
                path: [AXPathStep(role: "AXTextField", index: 0)],
                editable: false, secure: true)
        }
        #expect(Fingerprint.make(input("SENTINEL-1")) == Fingerprint.make(input("SENTINEL-2")))
        let canonical = String(decoding: Fingerprint.canonical(input("SENTINEL-1")), as: UTF8.self)
        #expect(!canonical.contains("SENTINEL"))
        #expect(canonical.contains("Password"))
    }

    @Test func resortingNonEditableCellsChangesFingerprints() {
        func cells(_ names: [String]) -> [String] {
            names.enumerated().map { index, name in
                Fingerprint.make(
                    FingerprintInput.row(
                        role: "AXRow", label: nil, value: nil, near: nil, childText: name,
                        frame: WalkFrame(x: 0, y: index * 24, w: 300, h: 24),
                        path: [
                            AXPathStep(role: "AXTable", index: 0), AXPathStep(role: "AXRow", index: index),
                        ],
                        editable: false, secure: false))
            }
        }
        let sorted = cells(["Alice", "Bob", "Carol"])
        let resorted = cells(["Carol", "Bob", "Alice"])
        #expect(sorted[0] != resorted[0])
        #expect(sorted[2] != resorted[2])
        // Bob stays in the middle row with the same text, so it keeps its fingerprint.
        #expect(sorted[1] == resorted[1])
    }

    @Test func contentIsCapped() {
        let long = String(repeating: "b", count: 2_000)
        let input = FingerprintInput(
            role: "AXStaticText", label: nil, frame: nil, content: long + "x", path: [])
        #expect(input.content.unicodeScalars.count == 2_000)
        #expect(
            Fingerprint.make(input)
                == Fingerprint.make(
                    FingerprintInput(role: "AXStaticText", label: nil, frame: nil, content: long, path: [])))
    }

    // MARK: Gen counter

    @Test func genStartsAtOneAndStepsByOne() {
        var counter = GenCounter()
        #expect(counter.next() == 1)
        #expect(counter.current == 1)
        for expected in Int64(2)...20 {
            #expect(counter.next() == expected)
        }
    }

    @Test func sameInputsTwiceKeepFingerprintsWhileGenAdvances() {
        var counter = GenCounter()
        let inputs = (0..<5).map { index in
            FingerprintInput(
                role: "AXButton", label: "B\(index)", frame: WalkFrame(x: index * 40, y: 0, w: 30, h: 20),
                content: nil, path: [AXPathStep(role: "AXButton", index: index)])
        }
        let first = (counter.next(), inputs.map(Fingerprint.make))
        let second = (counter.next(), inputs.map(Fingerprint.make))
        #expect(second.0 == first.0 + 1)
        #expect(first.1 == second.1)
    }
}
