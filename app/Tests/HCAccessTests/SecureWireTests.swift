import Foundation
import HCAccess
import HCAccessTestSupport
import HCProtocol
import Testing

/// F024: `ObservationRows.element` maps walk rows to wire elements and enforces redaction itself.
extension HCAccessSecureTests {
    static let fixture = AccessPaths.app.deletingLastPathComponent()
        .appendingPathComponent("protocol/fixtures/valid/observation--secure-rows.json")
    static let fingerprint = "fp_00000000000000c1"

    /// The fixture message, with its elements swapped for `elements`, encoded canonically (schema-checked).
    private func encode(_ elements: [Element]) throws -> Data {
        var message = try HCMessage.decode(line: Data(contentsOf: Self.fixture))
        guard case .observation(var body) = message.body else {
            throw HCProtocolError(stage: .model, keyword: "test")
        }
        body.elements = elements
        message.body = .observation(body)
        return try message.encodeCanonical()
    }

    /// Window holding the three secure variants of the fixture, in its order, with its labels and frames.
    private func fixtureTree() -> FakeAXBackend {
        let fake = FakeAXBackend()
        // A standard window: the fixture's rows carry container "none" (F137).
        let window = fake.add(element("AXWindow", title: "Sign in", subrole: "AXStandardWindow"))
        let password = fake.add(
            element(
                "AXSecureTextField", title: "Password", value: .string("SENTINEL"),
                frame: AXRect(x: 700, y: 460, width: 200, height: 24)), under: window)
        let passcode = fake.add(
            element(
                "AXTextField", title: "Passcode", subrole: "AXSecureTextField", value: .string("SENTINEL"),
                frame: AXRect(x: 700, y: 500, width: 200, height: 24)), under: window)
        let reveal = fake.add(
            element("AXButton", title: "Reveal", frame: AXRect(x: 910, y: 460, width: 24, height: 24)),
            under: window)
        fake.inject(.throw, .subrole, at: reveal)
        for index in [password, passcode, reveal] {
            fake.update(index) {
                $0.enabled = true
                $0.valueSettable = true
            }
        }
        fake.update(passcode) { $0.focused = true }
        fake.appFocused = passcode
        return fake
    }

    @Test func fixtureRowsMapToByteIdenticalCanonicalElements() throws {
        let bytes = try Data(contentsOf: Self.fixture)
        let message = try HCMessage.decode(line: bytes)
        guard case .observation(let body) = message.body else {
            throw HCProtocolError(stage: .model, keyword: "test")
        }
        let rows = walk(fixtureTree()).rows.filter(\.secure)
        #expect(rows.count == body.elements.count)
        // Refs and fingerprints come from the fixture (F025 supplies real ones), so only F024's mapping is tested.
        let mapped = zip(rows, body.elements).map { row, wire in
            ObservationRows.element(from: row, ref: wire.ref, fingerprint: wire.fingerprint)
        }
        #expect(mapped == body.elements)
        #expect(try encode(mapped) == bytes)
    }

    @Test func secureVariantsKeepTheirRawRoleOnTheWire() throws {
        let rows = walk(fixtureTree()).rows.filter(\.secure)
        let elements = rows.map {
            ObservationRows.element(from: $0, ref: "e1", fingerprint: Self.fingerprint)
        }
        #expect(elements.map(\.role) == ["AXSecureTextField", "AXTextField", "AXButton"])
        for element in elements {
            #expect(element.secure)
            #expect(element.value == nil)
            #expect(element.near == nil)
            #expect(!element.flags.contains(.editable))
        }
    }

    @Test func mappingForcesRedactionWhateverTheRowHolds() throws {
        let row = WalkRow(
            role: "AXTextField", label: "Password", value: "SENTINEL", near: "SENTINEL",
            frame: frame(1, 2, 3, 4), flags: [.enabled, .editable, .focused], secure: true)
        let element = ObservationRows.element(from: row, ref: "e9", fingerprint: Self.fingerprint)
        #expect(element.value == nil)
        #expect(element.near == nil)
        #expect(element.label == "Password")
        #expect(element.role == "AXTextField")
        #expect(element.flags == [.enabled, .focused])
        let bytes = try encode([element])
        let text = try #require(String(data: bytes, encoding: .utf8))
        #expect(!text.contains("SENTINEL"))
        #expect(text.contains("\"near\":null"))
        #expect(text.contains("\"secure\":true"))
        #expect(text.contains("\"value\":null"))
    }

    @Test func nonSecureRowMapsEveryField() {
        let row = WalkRow(
            role: "AXTextField", label: nil, value: "typed", near: "Name", frame: frame(5, 6, 7, 8),
            flags: [.enabled, .focused, .editable, .selected, .expanded])
        let element = ObservationRows.element(from: row, ref: "e3", fingerprint: Self.fingerprint)
        #expect(
            element
                == Element(
                    ref: "e3", role: "AXTextField", label: nil, value: "typed", near: "Name",
                    frame: Rect(x: 5, y: 6, w: 7, h: 8),
                    flags: [.enabled, .focused, .editable, .selected, .expanded],
                    fingerprint: Self.fingerprint, secure: false, container: .dialog))
    }

    @Test func mappedElementsPassTheSchema() throws {
        let rows = walk(try loadTree("web_like")).rows
        let elements = rows.enumerated().map { index, row in
            ObservationRows.element(from: row, ref: "e\(index + 1)", fingerprint: Self.fingerprint)
        }
        let text = try #require(String(data: try encode(elements), encoding: .utf8))
        #expect(!text.contains("SENTINEL"))
        #expect(elements.filter(\.secure).count == 1)
    }
}
