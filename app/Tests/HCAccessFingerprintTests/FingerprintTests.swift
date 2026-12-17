import Foundation
import HCAccess
import HCProtocol
import Testing

/// F025 phase A: `Fingerprint.make` over `FingerprintInput` (ADR 0008). Pure; no walk, no fakes.
@Suite struct HCAccessFingerprintTests {
    static let fixture = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("protocol/fixtures/valid/observation.json")

    func path(_ steps: (String, Int)...) -> [AXPathStep] {
        steps.map { AXPathStep(role: $0.0, index: $0.1) }
    }

    func button(x: Int = 100, y: Int = 40, label: String? = "Save") -> FingerprintInput {
        FingerprintInput(
            role: "AXButton", label: label, frame: WalkFrame(x: x, y: y, w: 80, h: 24), content: nil,
            path: path(("AXGroup", 0), ("AXButton", 2)))
    }

    func matchesSchema(_ fingerprint: String) -> Bool {
        fingerprint.wholeMatch(of: /fp_[0-9a-f]{16}/) != nil
    }

    // MARK: Golden (computed independently: Python hashlib over the ADR 0008 encoding)

    @Test func goldenWithNegativeCoordinate() {
        let input = FingerprintInput(
            role: "AXButton", label: "Save", frame: WalkFrame(x: -1, y: 20, w: 80, h: 24), content: nil,
            path: path(("AXGroup", 0), ("AXButton", 2)), window: "Untitled")
        #expect(Fingerprint.make(input) == "fp_df9225ca842889c6")
    }

    @Test func goldenWithMissingFrameAndContent() {
        let input = FingerprintInput(
            role: "AXStaticText", label: nil, frame: nil, content: "Total: 42",
            path: path(("AXGroup", 1), ("AXStaticText", 0)))
        #expect(Fingerprint.make(input) == "fp_81f47f774d479bdd")
    }

    @Test func goldenWithUnknownRoleStep() {
        let input = FingerprintInput(
            role: "AXCell", label: "", frame: .zero, content: "", path: path(("?", 0)), window: "Inbox – Mail"
        )
        #expect(Fingerprint.make(input) == "fp_ab226eb2a8660082")
    }

    @Test func canonicalBytesAreLengthPrefixedFieldsInOrder() {
        let input = FingerprintInput(
            role: "AXButton", label: "Ok", frame: WalkFrame(x: -1, y: 8, w: 15, h: 16), content: "é",
            path: path(("AXGroup", 0), ("AXButton", 3)), window: "Draft")
        var expected = Data()
        for field in ["hcfp2", "Draft", "AXButton", "Ok", "-1,1,1,2", "é", "AXGroup#0/AXButton#3"] {
            let bytes = Data(field.utf8)
            withUnsafeBytes(of: UInt32(bytes.count).bigEndian) { expected.append(contentsOf: $0) }
            expected.append(bytes)
        }
        #expect(Fingerprint.canonical(input) == expected)
    }

    @Test func windowTitleIsCappedAndChangesTheFingerprint() {
        var first = button()
        first.window = "Draft 1"
        var second = button()
        second.window = "Draft 2"
        #expect(Fingerprint.make(first) != Fingerprint.make(second))
        #expect(Fingerprint.make(first) != Fingerprint.make(button()))
        let none = FingerprintInput(
            role: "AXButton", label: "Save", frame: WalkFrame(x: 100, y: 40, w: 80, h: 24), content: nil,
            path: path(("AXGroup", 0), ("AXButton", 2)), window: nil)
        #expect(none.window == "")
        #expect(Fingerprint.make(none) == Fingerprint.make(button()))
        let long = String(repeating: "w", count: 2_000)
        let capped = FingerprintInput(
            role: "AXButton", label: nil, frame: nil, content: nil, path: [], window: long + "tail")
        #expect(capped.window.unicodeScalars.count == 2_000)
    }

    @Test func rolesAreNormalizedSoPathsCannotAlias() {
        // A caller (replay, MCP) passing "#" or "/" in a role must not forge another path's encoding.
        let forged = AXPathStep(role: "AXGroup#0/AXButton", index: 2)
        #expect(forged.role == "AXUnknown")
        #expect(AXPathStep(role: "?", index: 0).role == "?")
        #expect(AXPathStep(role: "", index: 0).role == "AXUnknown")
        #expect(AXPathStep(role: "AXButton", index: 1).role == "AXButton")
        let input = FingerprintInput(
            role: "AXButton/AXGroup#1", label: nil, frame: nil, content: nil, path: [forged])
        #expect(input.role == "AXUnknown")
        let honest = FingerprintInput(
            role: "AXButton", label: nil, frame: nil, content: nil,
            path: path(("AXGroup", 0), ("AXButton", 2)))
        let aliased = FingerprintInput(
            role: "AXButton", label: nil, frame: nil, content: nil, path: [forged])
        #expect(Fingerprint.make(honest) != Fingerprint.make(aliased))
        #expect(AXPathStep.step(at: 0, among: ["AX#1"]).role == "AXUnknown")
    }

    @Test func missingFrameBucketIsDash() {
        let input = FingerprintInput(role: "AXButton", label: nil, frame: nil, content: nil, path: [])
        let canonical = Fingerprint.canonical(input)
        #expect(canonical.range(of: Data([0, 0, 0, 1, UInt8(ascii: "-")])) != nil)
        #expect(Fingerprint.make(input) != Fingerprint.make(button()))
    }

    // MARK: Schema

    @Test func fingerprintMatchesSchemaPattern() {
        #expect(matchesSchema(Fingerprint.make(button())))
        #expect(matchesSchema(Fingerprint.make(button(x: -999_999, label: nil))))
    }

    @Test func elementWithFingerprintPassesEncodeCanonical() throws {
        var message = try HCMessage.decode(line: Data(contentsOf: Self.fixture))
        guard case .observation(var body) = message.body else {
            throw HCProtocolError(stage: .model, keyword: "test")
        }
        let row = WalkRow(role: "AXButton", label: "Save", frame: WalkFrame(x: 100, y: 40, w: 80, h: 24))
        let fingerprint = Fingerprint.make(button())
        body.elements = [ObservationRows.element(from: row, ref: "e1", fingerprint: fingerprint)]
        message.body = .observation(body)
        let text = try #require(String(data: try message.encodeCanonical(), encoding: .utf8))
        #expect(text.contains("\"fingerprint\":\"\(fingerprint)\""))
    }

    // MARK: Buckets

    @Test func bucketIsFloorDivisionByEight() {
        let cases: [(Int, Int)] = [
            (0, 0), (7, 0), (8, 1), (15, 1), (16, 2), (-1, -1), (-8, -1), (-9, -2), (-16, -2),
            (1_000_000, 125_000), (-1_000_000, -125_000),
        ]
        for (value, bucket) in cases {
            #expect(Fingerprint.bucket(value) == bucket, "bucket(\(value))")
        }
    }

    @Test func moveOfTwoPixelsInsideABucketKeepsTheFingerprint() {
        #expect(Fingerprint.make(button(x: 100)) == Fingerprint.make(button(x: 102)))
        #expect(Fingerprint.make(button(y: 40)) == Fingerprint.make(button(y: 42)))
    }

    @Test func moveAcrossABucketEdgeChangesTheFingerprint() {
        // Edge behaviour (ADR 0008): one pixel across an edge changes the bucket (103/8 = 12, 104/8 = 13).
        #expect(Fingerprint.make(button(x: 103)) != Fingerprint.make(button(x: 104)))
        #expect(Fingerprint.make(button(x: 0)) != Fingerprint.make(button(x: -1)))
    }

    @Test func moveOfFiftyPixelsChangesTheFingerprint() {
        #expect(Fingerprint.make(button(x: 100)) != Fingerprint.make(button(x: 150)))
        #expect(Fingerprint.make(button(y: 40)) != Fingerprint.make(button(y: 90)))
    }

    @Test func sizeChangeAcrossABucketChangesTheFingerprint() {
        var wider = button()
        wider.frame?.w = 120
        #expect(Fingerprint.make(wider) != Fingerprint.make(button()))
    }

    // MARK: Sensitivity

    @Test func labelChangeChangesTheFingerprint() {
        #expect(Fingerprint.make(button(label: "Save")) != Fingerprint.make(button(label: "Saved")))
        #expect(Fingerprint.make(button(label: "Save")) != Fingerprint.make(button(label: nil)))
    }

    @Test func missingAndEmptyLabelAreTheSame() {
        #expect(Fingerprint.make(button(label: nil)) == Fingerprint.make(button(label: "")))
    }

    @Test func roleChangeChangesTheFingerprint() {
        var link = button()
        link.role = "AXLink"
        #expect(Fingerprint.make(link) != Fingerprint.make(button()))
    }

    @Test func contentChangeChangesTheFingerprint() {
        var first = button(label: nil)
        first.content = "Alice"
        var second = first
        second.content = "Bob"
        #expect(Fingerprint.make(first) != Fingerprint.make(second))
        #expect(Fingerprint.make(first) != Fingerprint.make(button(label: nil)))
    }

    @Test func pathChangeChangesTheFingerprint() {
        var shifted = button()
        shifted.path = path(("AXGroup", 0), ("AXButton", 3))
        var deeper = button()
        deeper.path = path(("AXGroup", 0), ("AXGroup", 0), ("AXButton", 2))
        let base = Fingerprint.make(button())
        #expect(Fingerprint.make(shifted) != base)
        #expect(Fingerprint.make(deeper) != base)
    }

    @Test func fieldBoundariesCannotBeShifted() {
        // Length prefixes keep "ab"+"c" apart from "a"+"bc".
        let first = FingerprintInput(role: "AXab", label: "c", frame: nil, content: nil, path: [])
        let second = FingerprintInput(role: "AXa", label: "bc", frame: nil, content: nil, path: [])
        #expect(Fingerprint.make(first) != Fingerprint.make(second))
    }

    @Test func labelIsCappedAtTwoThousandScalars() {
        let long = String(repeating: "a", count: 2_000)
        #expect(Fingerprint.make(button(label: long)) == Fingerprint.make(button(label: long + "tail")))
        #expect(button(label: long + "tail").label.unicodeScalars.count == 2_000)
    }

    @Test func distinctRowsInOneObservationGetDistinctFingerprints() {
        var inputs: [FingerprintInput] = []
        for index in 0..<50 {
            // Same role, label and frame: only the path index tells twins apart.
            inputs.append(
                FingerprintInput(
                    role: "AXButton", label: "Item", frame: WalkFrame(x: 10, y: 10, w: 20, h: 20),
                    content: nil, path: path(("AXList", 0), ("AXButton", index))))
        }
        let fingerprints = inputs.map(Fingerprint.make)
        #expect(Set(fingerprints).count == inputs.count)
        #expect(fingerprints.allSatisfy(matchesSchema))
    }

    @Test func sameInputTwiceGivesTheSameFingerprint() {
        #expect(Fingerprint.make(button()) == Fingerprint.make(button()))
    }
}
