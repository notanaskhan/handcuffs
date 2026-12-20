import Foundation
import Testing

/// F186 batch B tool (docs/sprints/F186.md § 1.10): `hc-focus-probe` only reads. It never writes an AX
/// attribute, performs an action, posts an event, activates or opens an app, and it takes a closed bundle list.
extension HCAccessWalkTests {
    private static func probeSource() throws -> String {
        try AccessPaths.read(AccessPaths.app.appendingPathComponent("Sources/hc-focus-probe/main.swift"))
    }

    @Test func focusProbeNeverWritesOrActs() throws {
        let source = try Self.probeSource()
        for banned in [
            "AXUIElementSetAttributeValue", "AXUIElementPerformAction", "CGEvent", "activate(",
            "NSWorkspace.shared.open", "openApplication", "AXUIElementSetMessagingTimeout", "postToPid",
            "AXIsProcessTrustedWithOptions",
        ] {
            #expect(!source.contains(banned), "hc-focus-probe must not use \(banned)")
        }
        #expect(source.contains("AXUIElementCopyAttributeValue"))
        #expect(source.contains("Walker.walk"))
    }

    @Test func focusProbeTakesAClosedBundleList() throws {
        let source = try Self.probeSource()
        #expect(
            source.contains(
                #"let allowed: Set<String> = ["com.google.Chrome", "com.apple.Safari", "dev.hcfixture.FixtureApp"]"#
            ))
        #expect(!source.contains("print(value") && !source.contains("\\(value)"), "never prints a value")
        // Rev 3 LOW: fixtures commit browser chrome only; a label inside the web area (page text) is not printed.
        #expect(source.contains("let chromeLabel = row.inWeb == false ? row.label : nil"))
        // Rev 4 LOW: identifiers (the element's and every ancestor's) are gated the same way.
        #expect(source.contains("let chrome = focusedRow?.inWeb == false"))
        #expect(source.contains("(chrome ? node.flatMap { text($0, kAXIdentifierAttribute) } : nil)"))
        #expect(source.contains("(chrome ? text(current, kAXIdentifierAttribute) : nil)"))
    }
}
