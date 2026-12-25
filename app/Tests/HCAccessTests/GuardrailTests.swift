import Foundation
import HCAccess
import HCAccessTestSupport
import Testing

extension HCAccessWalkTests {
    /// Spelled in pieces so this file does not match its own scan.
    private static let realBackendName = "Real" + "AXBackend"

    @Test func noTestFileReferencesTheRealBackend() throws {
        let files = try AccessPaths.swiftFiles(in: AccessPaths.tests)
        #expect(files.count >= 5)
        for file in files {
            #expect(!(try AccessPaths.read(file)).contains(Self.realBackendName), "\(file.lastPathComponent)")
        }
    }

    @Test func onlyTheRealBackendImportsApplicationServices() throws {
        let files = try AccessPaths.swiftFiles(in: AccessPaths.sources)
        #expect(files.map(\.lastPathComponent).contains("\(Self.realBackendName).swift"))
        for file in files {
            let imports = try AccessPaths.read(file).split(separator: "\n")
                .filter { $0.hasPrefix("import ") || $0.contains("@_exported") }.map(String.init)
            let allowed: [String] =
                switch file.lastPathComponent {
                case "\(Self.realBackendName).swift": ["import ApplicationServices", "import Foundation"]
                case "ObservationRows.swift": ["import Foundation", "import HCProtocol"]
                // F025: SHA-256 for fingerprints (ADR 0008); CryptoKit is a system framework.
                case "Fingerprint.swift": ["import CryptoKit", "import Foundation"]
                // F065: the one AX write (ADR 0017), and the classifier's wire capability type.
                case "RealAXFlagBackend.swift": ["import ApplicationServices", "import Foundation"]
                // F049: the act path's AX calls (one write: kAXSelectedText).
                case "RealAXEditBackend.swift": ["import ApplicationServices", "import Foundation"]
                // F057: the one AXPress call and the read-back's links (ADR 0040).
                case "RealAXPressBackend.swift": ["import ApplicationServices", "import Foundation"]
                // pointer-click (ADR 0071): the one AX hit-test (AXUIElementCopyElementAtPosition).
                case "RealAXHitTest.swift": ["import ApplicationServices", "import Foundation"]
                // 2026-12-25: the point's owner (system-wide hit test, returns only a pid; read-only).
                case "RealAXPointOwner.swift": ["import ApplicationServices", "import Foundation"]
                // live map (protocol 1.25): targeted searches and batched reads, read-only except the flag lease.
                case "RealMapAX.swift": ["import ApplicationServices", "import Foundation"]
                // pointer-click ladder rung 3: the one selection write (kAXSelectedAttribute = true).
                case "RealAXSelectBackend.swift": ["import ApplicationServices", "import Foundation"]
                // click-identity (ADR 0082): read-only batched reads and the hit chain (never a value, never a write).
                case "RealAXBatchRead.swift": ["import ApplicationServices", "import Foundation"]
                case "ElectronShape.swift": ["import Foundation", "import HCProtocol"]
                default: ["import Foundation"]
                }
            #expect(imports.allSatisfy(allowed.contains), "\(file.lastPathComponent): \(imports)")
        }
    }

    /// Tightened by F024 (Rev 2 item 7): HCAccess depends on HCProtocol and nothing else.
    @Test func accessTargetDependsOnlyOnProtocol() throws {
        let manifest = try AccessPaths.read(AccessPaths.app.appendingPathComponent("Package.swift"))
        let line = try #require(manifest.split(separator: "\n").first { $0.contains("name: \"HCAccess\"") })
        #expect(
            line.trimmingCharacters(in: .whitespaces)
                == ".target(name: \"HCAccess\", dependencies: [\"HCProtocol\"]),")
    }

    @Test func attributeSetIsClosedAndHasNoTextContent() {
        let names = Set(AXAttr.allCases.map(\.rawValue))
        #expect(
            names == [
                "role", "subrole", "title", "description", "help", "value", "position", "size", "enabled",
                "focused",
                "selected", "expanded", "children", "visibleRows",
                // F023: visible-first walk (element lists only, no text content).
                "visibleChildren", "header",
                // F186 Rev 3: the window's default button (an element reference, read once per window).
                "defaultButton",
                // return-smart: a text row's suggestion-list tokens (short ARIA tokens, never text content).
                "autocompleteValue", "hasPopup", "popupValue",
                // v0.2 (protocol v1.19): a web area's AXURL, reduced to its host in HCClient (CuService.site)
                "url",
            ])
        #expect(
            names.allSatisfy {
                !$0.lowercased().contains("selectedtext") && !$0.lowercased().contains("range")
            })
    }

    @Test func handlesAreSendableAndHashable() {
        func requireSendable<T: Sendable>(_: T.Type) {}
        requireSendable(AXNode.self)
        requireSendable(AXAttrValue.self)
        requireSendable(WalkResult.self)
        let fake = FakeAXBackend()
        let one = fake.add(element("AXWindow"))
        #expect(fake.node(one) == fake.node(one))
        #expect(Set([fake.node(one), fake.node(one)]).count == 1)
        #expect(fake.node(one) != fake.node(one + 1))
    }
}
