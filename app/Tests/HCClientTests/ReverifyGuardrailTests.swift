import Foundation
import Testing

/// F050 G-ActWalk (docs/sprints/F050.md § 11.7, mutant M28): the act path's walk is `ActWalk.rows`, the one
/// the ReverifyTests drive. `ActWiring` never walks inline, and nothing else in HCClient walks an app besides
/// the observe service.
struct ReverifyGuardrailTests {
    static let walkers: Set<String> = ["HCClient/ActWalk.swift", "HCClient/ObserveService.swift"]

    static func violations(_ files: [SourceFile]) -> [String] {
        var found: [String] = []
        let client = files.filter { $0.path.hasPrefix("HCClient/") }
        let walking = ActGuardrailTests.hits("Walker" + ".walk(", client)
        if !walking.isSubset(of: walkers) {
            found.append("walks in \(walking.subtracting(walkers).sorted())")
        }
        let wiring = client.first { $0.path == "HCClient/ActWiring.swift" }
        if let wiring, !SwiftSource.code(wiring.text).contains("ActWalk" + ".rows(") {
            found.append("ActWiring.swift doesn't use ActWalk.rows")
        }
        if wiring == nil { found.append("no ActWiring.swift") }
        return found
    }

    @Test func theActWalkIsActWalkRows() throws {
        #expect(Self.violations(try SwiftSource.files(under: ActGuardrailTests.sources)) == [])
    }

    @Test func anInlineWalkInTheWiringIsCaught() {
        let planted = [
            SourceFile(
                path: "HCClient/ActWiring.swift",
                text: "let w = Walker" + ".walk(pid: pid, backend: backend)\n"),
            SourceFile(path: "HCClient/ActWalk.swift", text: "Walker" + ".walk(pid: pid, backend: b)\n"),
        ]
        #expect(Self.violations(planted).count == 2)
    }
}
