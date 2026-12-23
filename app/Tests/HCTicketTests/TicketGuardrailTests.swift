import Foundation
import Testing

/// Static checks (F037 rev 2 items 9 and 10): constant-time comparison only, and only HCTicket reads the
/// session's ticket key from the bridge.
extension HCTicketTests {
    /// Source with `//` comments removed, so docs may describe what the code never does.
    private static func code(_ file: URL) throws -> String {
        try TicketRepo.read(file).split(separator: "\n", omittingEmptySubsequences: false)
            .map { line in line.range(of: "//").map { String(line[..<$0.lowerBound]) } ?? String(line) }
            .joined(separator: "\n")
    }

    @Test func verifierComparesInConstantTimeOnly() throws {
        let files = try TicketRepo.swiftFiles(in: TicketRepo.sources.appendingPathComponent("HCTicket"))
        #expect(!files.isEmpty)
        let all = try files.map(Self.code).joined(separator: "\n")
        #expect(all.contains("isValidAuthenticationCode"))
        for line in all.split(separator: "\n") where line.contains("==") || line.contains("!=") {
            let lowered = line.lowercased()
            for word in ["ticket", "mac", "key", "code", "digest"] {
                #expect(!lowered.contains(word), "equality near secret bytes: \(line)")
            }
        }
        #expect(!all.contains("elementsEqual"))
    }

    @Test func onlyHCTicketReadsTheBridgeTicketKey() throws {
        let call = "ticketKey" + "()"
        for file in try TicketRepo.swiftFiles(in: TicketRepo.sources) {
            let path = file.path.replacingOccurrences(of: TicketRepo.sources.path + "/", with: "")
            guard try Self.code(file).contains(call) else { continue }
            // F049: HCBridge's `HCClient.ticketKey()` forwards the stored bridge's key to the act path's
            // TicketVerifier (HCClient/ActWiring.swift builds the verifier with it as its key source). F053: the
            // bring-forward wiring builds its own verifier on the same key (bring_forward tickets).
            let allowed =
                path.hasPrefix("HCTicket/") || path == "HCBridge/Bridge.swift"
                || path == "HCBridge/HCClient.swift"
                || path == "HCClient/ActWiring.swift" || path == "HCClient/BringForwardWiring.swift"
                || path == "HCClient/CuWiring.swift"  // vision-core: the `input` verifier
            #expect(allowed, "\(path) reads the ticket key")
        }
    }

    @Test func packageDeclaresHCTicketOnProtocolAndBridgeOnly() throws {
        let manifest = try TicketRepo.read(TicketRepo.root.appendingPathComponent("app/Package.swift"))
        let lines = manifest.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
        #expect(lines.contains(".target(name: \"HCTicket\", dependencies: [\"HCProtocol\", \"HCBridge\"]),"))
        let imports = try TicketRepo.swiftFiles(in: TicketRepo.sources.appendingPathComponent("HCTicket"))
            .flatMap { try TicketRepo.read($0).split(separator: "\n").filter { $0.hasPrefix("import ") } }
        #expect(
            Set(imports).isSubset(of: [
                "import CryptoKit", "import Foundation", "import HCBridge", "import HCProtocol",
            ]))
    }
}
