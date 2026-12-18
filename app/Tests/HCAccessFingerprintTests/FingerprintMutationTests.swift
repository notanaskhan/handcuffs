import Foundation
import HCAccess
import Testing

/// F058 notes (F025 evaluation, minor): `FingerprintInput` and `AXPathStep` fields are mutable, so a replay or
/// MCP caller could set `role = "AX#1"` or put `/` and `#` into a field after `init`. `Fingerprint.canonical`
/// must normalise again, so the mutated input hashes exactly like one built through `init`.
extension HCAccessFingerprintTests {
    @Test func fieldsMutatedAfterInitAreNormalisedByCanonical() {
        let path = [AXPathStep(role: "AXGroup", index: 0), AXPathStep(role: "AXButton", index: 2)]
        let built = FingerprintInput(
            role: "AX#1", label: "Save", frame: WalkFrame(x: 1, y: 2, w: 3, h: 4), content: nil,
            path: [AXPathStep(role: "a/b", index: 0), AXPathStep(role: "AX#1", index: 2)], window: "Doc")
        var mutated = FingerprintInput(
            role: "AXButton", label: "Save", frame: WalkFrame(x: 1, y: 2, w: 3, h: 4), content: nil,
            path: path,
            window: "Doc")
        mutated.role = "AX#1"
        mutated.path[0].role = "a/b"
        mutated.path[1].role = "AX#1"
        #expect(Fingerprint.canonical(mutated) == Fingerprint.canonical(built))
        #expect(Fingerprint.make(mutated) == Fingerprint.make(built))
        // Neither "#" nor "/" from a role survives into the canonical path field (no aliasing of steps).
        let text = String(decoding: Fingerprint.canonical(mutated), as: UTF8.self)
        #expect(!text.contains("AX#1") && !text.contains("a/b"))
    }

    @Test func aMutatedOverlongLabelIsCappedByCanonical() {
        let long = String(repeating: "x", count: 5_000)
        let built = FingerprintInput(role: "AXButton", label: long, frame: nil, content: long, path: [])
        var mutated = FingerprintInput(role: "AXButton", label: "", frame: nil, content: "", path: [])
        mutated.label = long
        mutated.content = long
        mutated.window = ""
        #expect(Fingerprint.canonical(mutated) == Fingerprint.canonical(built))
    }
}
