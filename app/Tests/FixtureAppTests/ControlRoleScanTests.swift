import Foundation
import Testing

// Guards the fix for the AXUnknown fixture controls (seen live on macOS 27.2, ELEMENTS.md "Roles under
// SwiftUI"): inside an NSViewRepresentable, an NSControl that calls `setAccessibilityElement(_:)` reads as
// role AXUnknown, and one that overrides `accessibilityChildren()` lists itself as its own child. The AppKit
// controls must hide only through their `isAccessibilityElement()` override.

/// The NSControl subclasses in AppKitControls.swift whose AppKit role must reach the AX tree.
private let controlClasses = [
    "FixtureTextField: NSTextField", "FixtureButton: NSButton", "FixtureSearchField: NSSearchField",
]

/// The body of `final class <declaration> { … }`, up to the first line that is a bare `}`.
func classBody(_ declaration: String, in source: String) -> String? {
    guard let start = source.range(of: "final class \(declaration) {") else { return nil }
    guard let end = source.range(of: "\n}\n", range: start.upperBound..<source.endIndex) else { return nil }
    return String(source[start.upperBound..<end.lowerBound])
}

@Test func controlSubclassesKeepTheirAppKitRole() throws {
    let source = try SourcePaths.read(fixtureFile: "AppKitControls.swift")
    for declaration in controlClasses {
        let body = try #require(classBody(declaration, in: source), "\(declaration) not found")
        #expect(!body.contains("accessibilityChildren"), "\(declaration) overrides accessibilityChildren")
        #expect(!body.contains("setAccessibilityElement("), "\(declaration) calls setAccessibilityElement")
        #expect(!body.contains("accessibilityRole"), "\(declaration) should keep AppKit's own role")
        #expect(
            body.contains("override func isAccessibilityElement()"), "\(declaration) needs --opaque hiding")
    }
}

@Test func controlViewsNeverSetAccessibilityElement() throws {
    // Controls.swift hosts only the NSControl-backed views (Increment, Counter, Title).
    let source = try SourcePaths.read(fixtureFile: "Controls.swift")
    #expect(!source.contains("setAccessibilityElement("))
    #expect(source.contains("button.axHidden = model.isOpaque"))
    #expect(source.contains("label.axHidden = isOpaque"))
    #expect(source.contains("field.axHidden = model.isOpaque"))
}

@Test func titleValueSetWritesTheStringValue() throws {
    // NSTextField's own setAccessibilityValue leaves stringValue unchanged, so the fixture sets it itself,
    // after the --lying-set guard.
    let source = try SourcePaths.read(fixtureFile: "AppKitControls.swift")
    let body = try #require(classBody("FixtureTextField: NSTextField", in: source))
    let guardRange = try #require(body.range(of: "guard model.allowsAXWrites else { return }"))
    let assign = try #require(body.range(of: "stringValue = text"))
    #expect(guardRange.upperBound <= assign.lowerBound)
    #expect(body.contains("model.accept(text)"))
}

@Test func classBodyFindsOnlyTheNamedClass() {
    let source = "final class A: X {\n    func a() {}\n}\n\nfinal class B: Y {\n    func b() {}\n}\n"
    #expect(classBody("A: X", in: source) == "\n    func a() {}")
    #expect(classBody("B: Y", in: source) == "\n    func b() {}")
    #expect(classBody("C: Z", in: source) == nil)
}

@Test func lyingSetAlsoIgnoresSelectedTextWrites() throws {
    // --lying-set covers the client's insert path too: kAXSelectedText and kAXSelectedTextRange sets on Title
    // report success and change nothing (batch B 1.3 and F061 B1 expect `no_effect`).
    let source = try SourcePaths.read(fixtureFile: "AppKitControls.swift")
    let body = try #require(classBody("FixtureTextField: NSTextField", in: source))
    let setters = [
        "setAccessibilitySelectedText(_ text: String?)",
        "setAccessibilitySelectedTextRange(_ range: NSRange)",
    ]
    for setter in setters {
        let start = try #require(body.range(of: "override func \(setter) {"), "\(setter) not overridden")
        let end = try #require(body.range(of: "\n    }\n", range: start.upperBound..<body.endIndex))
        let method = body[start.upperBound..<end.lowerBound]
        let lie = try #require(
            method.range(of: "guard model.allowsAXWrites else { return }"), "\(setter): no lie")
        let edit = try #require(method.range(of: "currentEditor()"), "\(setter): no field editor write")
        #expect(lie.upperBound <= edit.lowerBound, "\(setter): the --lying-set guard must come first")
    }
}
