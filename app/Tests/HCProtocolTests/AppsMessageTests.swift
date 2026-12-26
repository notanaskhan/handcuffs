import Foundation
import Testing

@testable import HCProtocol

/// F191 (protocol v1.12): `apps` (brain → client) and `apps_result` (client → brain) are agent-scoped, closed,
/// and carry no paths; the worst-case answer stays under the 4 MiB frame cap and the schema counts scalars.
@Suite struct AppsMessageTests {
    static func fixture(_ name: String, _ kind: String = "valid") -> Data {
        Repo.data(Repo.fixtures.appendingPathComponent("\(kind)/\(name).json"))
    }

    static let valid = Repo.fixtures("valid").filter { Repo.typeName($0).hasPrefix("apps") }
    static let invalid = Repo.fixtures("invalid").filter { Repo.typeName($0).hasPrefix("apps") }

    @Test func fixtureCounts() {
        #expect(Self.valid.count == 9 && Self.invalid.count == 26)
    }

    @Test(arguments: valid)
    func appsFixturesRoundTrip(_ url: URL) throws {
        let bytes = Repo.data(url)
        #expect(try HCMessage.decode(line: bytes).encodeCanonical() == bytes)
    }

    @Test(arguments: invalid)
    func appsInvalidFixturesRefused(_ url: URL) {
        #expect(throws: HCProtocolError.self) { try HCMessage.decode(line: Repo.data(url)) }
    }

    @Test func appsDecodesToItsBody() throws {
        let message = try HCMessage.decode(line: Self.fixture("apps--private-app"))
        #expect(
            message.agent == "agt_fixture"
                && message.body == .apps(AppsBody(privateApp: "com.apple.TextEdit")))
    }

    @Test func appsResultFactoryWritesTheFixturesBytes() throws {
        let body = AppsResultBody(
            replyTo: "msg_0060apps", status: .listed, reason: nil, truncated: false,
            apps: [
                CatalogEntry(bundleId: "com.apple.Safari", name: "Safari", pids: [], installed: true),
                CatalogEntry(
                    bundleId: "com.google.Chrome", name: "Google Chrome", pids: [612], installed: true),
            ])
        let message = HCMessage.appsResult(
            id: "msg_0061appsresult", tsNs: 402_077_651_757_661, agent: "agt_fixture", body: body)
        #expect(try message.encodeCanonical() == Self.fixture("apps_result--listed"))
        let refused = HCMessage.appsResult(
            id: "msg_0061appsresult", tsNs: 402_077_651_757_661, agent: "agt_fixture",
            body: AppsResultBody(
                replyTo: "msg_0060apps", status: .refused, reason: .privateMode, truncated: false, apps: []))
        #expect(try refused.encodeCanonical() == Self.fixture("apps_result--refused-private-mode"))
    }

    @Test func directions() {
        #expect(HCMessageType.brainToClient.contains(.apps) && !HCMessageType.clientToBrain.contains(.apps))
        #expect(
            HCMessageType.clientToBrain.contains(.appsResult)
                && !HCMessageType.brainToClient.contains(.appsResult))
    }

    @Test func minorIsTwelve() {
        #expect(ProtocolVersion.minor == 29)  // R3 v1.29 (vision, sliders, hover, frames, drag) moved it on
    }

    @Test func worstCaseMessageUnderFrameCap() throws {
        var apps: [CatalogEntry] = []
        for i in 0..<2000 {
            let stem = String(format: "a%04d.", i)
            apps.append(
                CatalogEntry(
                    bundleId: stem + String(repeating: "x", count: 255 - stem.count),
                    name: String(repeating: "\u{0001}", count: 128),
                    pids: (0..<16).map { Int64(2_147_483_647 - $0 - 16 * i) }, installed: true))
        }
        let message = HCMessage.appsResult(
            tsNs: 1, agent: "agt_cli",
            body: AppsResultBody(
                replyTo: "msg_0060apps", status: .listed, reason: nil, truncated: true, apps: apps))
        let line = try message.encodeCanonical()
        #expect(line.count < 4 * 1024 * 1024)
        #expect(try HCMessage.decode(line: line) == message)
    }
}
