import AppKit
import ApplicationServices
import Foundation
import HCAccess

// F186 batch B tool (docs/sprints/F186.md § 1.10, B1/B3): a read-only look at the focused element of one
// allowed app, printed as one JSON object (the omnibox fixture format). It runs the real walk and prints only
// the focused row's facts (role, subrole, in_web, container, label capped at 64), the length and scheme class
// of its value (never the text), and, read directly, the element's AX identifier and its ancestry up to the
// window (role, subrole, identifier per level; no titles, no values). It never writes, acts, posts input,
// brings an app forward or prompts for Accessibility. Usage: hc-focus-probe --bundle <id>

let allowed: Set<String> = ["com.google.Chrome", "com.apple.Safari", "dev.hcfixture.FixtureApp"]
let arguments = Array(CommandLine.arguments.dropFirst())
guard arguments.count == 2, arguments[0] == "--bundle", allowed.contains(arguments[1]) else {
    FileHandle.standardError.write(
        Data("usage: hc-focus-probe --bundle <\(allowed.sorted().joined(separator: "|"))>\n".utf8))
    exit(2)
}
let bundle = arguments[1]
guard AXIsProcessTrusted() else {
    print("not trusted")
    exit(3)
}
guard let app = NSRunningApplication.runningApplications(withBundleIdentifier: bundle).first else {
    print("not running")
    exit(4)
}
let pid = app.processIdentifier

/// One string attribute, at most 64 UTF-16 units; nil when unsupported, empty, longer or not a string.
func text(_ element: AXUIElement, _ attribute: String) -> String? {
    var raw: CFTypeRef?
    guard AXUIElementCopyAttributeValue(element, attribute as CFString, &raw) == .success,
        let string = raw as? String, !string.isEmpty, string.utf16.count <= 64
    else { return nil }
    return string
}

func parent(of element: AXUIElement) -> AXUIElement? {
    var raw: CFTypeRef?
    guard AXUIElementCopyAttributeValue(element, kAXParentAttribute as CFString, &raw) == .success,
        let raw, CFGetTypeID(raw) == AXUIElementGetTypeID()
    else { return nil }
    return (raw as! AXUIElement)
}

/// Rev 4: a window's `kAXDefaultButtonAttribute`: "element", "missing" or "error" (never its title).
func defaultButton(_ window: AXUIElement) -> String {
    var raw: CFTypeRef?
    switch AXUIElementCopyAttributeValue(window, kAXDefaultButtonAttribute as CFString, &raw) {
    case .success: return raw.map { CFGetTypeID($0) == AXUIElementGetTypeID() } == true ? "element" : "other"
    case .noValue, .attributeUnsupported: return "missing"
    default: return "error"
    }
}

/// The scheme class of the field text: none / http / https / other. The text itself is never printed.
func schemeClass(_ field: String?) -> String {
    guard let field, let colon = field.firstIndex(of: ":") else { return "none" }
    let scheme = field[..<colon].lowercased()
    guard !scheme.isEmpty,
        scheme.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || "+.-".contains($0)) })
    else { return "none" }
    return ["http", "https"].contains(scheme) ? scheme : "other"
}

let walked = Walker.walk(pid: pid, backend: RealAXBackend())
let version = app.bundleURL.flatMap {
    Bundle(url: $0)?.infoDictionary?["CFBundleShortVersionString"] as? String
}
var output: [String: Any] = ["bundle_id": bundle, "walk_truncated": walked.truncated]
output["browser_version"] = version ?? NSNull()
output["macos_version"] = ProcessInfo.processInfo.operatingSystemVersionString
let focusedRow = walked.rows.first(where: { $0.flags.contains(.focused) })
// Rev 4 LOW: identifiers are printed only for browser chrome too (the focused row is known to be outside the web).
let chrome = focusedRow?.inWeb == false
if let row = focusedRow {
    var facts: [String: Any] = ["role": row.role, "container": row.container.rawValue, "secure": row.secure]
    facts["subrole"] = row.subrole ?? NSNull()
    facts["in_web"] = row.inWeb.map { $0 as Any } ?? NSNull()
    // Rev 3 LOW: fixtures commit browser chrome only; a label inside (or maybe inside) the web area is page text.
    let chromeLabel = row.inWeb == false ? row.label : nil
    facts["label"] = chromeLabel.map { String($0.prefix(64)) } ?? NSNull()
    facts["window_default_button"] = row.windowDefaultButton.map { $0 as Any } ?? NSNull()
    facts["value_length"] = row.value.map { $0.utf16.count as Any } ?? NSNull()
    facts["value_scheme"] = schemeClass(row.value)
    output["focused_row"] = facts
} else {
    output["focused_row"] = NSNull()
}

var focusRaw: CFTypeRef?
let appElement = AXUIElementCreateApplication(pid)
if AXUIElementCopyAttributeValue(appElement, kAXFocusedUIElementAttribute as CFString, &focusRaw) == .success,
    let focusRaw, CFGetTypeID(focusRaw) == AXUIElementGetTypeID()
{
    var node: AXUIElement? = (focusRaw as! AXUIElement)
    output["identifier"] = (chrome ? node.flatMap { text($0, kAXIdentifierAttribute) } : nil) ?? NSNull()
    var ancestry: [[String: Any]] = []
    while let current = node, ancestry.count < 32 {
        let role = text(current, kAXRoleAttribute)
        var level: [String: Any] = [:]
        level["role"] = role ?? NSNull()
        level["subrole"] = text(current, kAXSubroleAttribute) ?? NSNull()
        level["identifier"] = (chrome ? text(current, kAXIdentifierAttribute) : nil) ?? NSNull()
        level["default_button"] = role == kAXWindowRole ? defaultButton(current) : NSNull()
        ancestry.append(level)
        if role == kAXWindowRole { break }
        node = parent(of: current)
    }
    output["ancestry"] = ancestry
}
let data = try JSONSerialization.data(withJSONObject: output, options: [.sortedKeys, .prettyPrinted])
print(String(decoding: data, as: UTF8.self))
