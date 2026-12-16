// Spike (throwaway): act on a background app through Accessibility only.
// Finds one element in a throwaway window and either presses it (AXPress) or
// sets its text (AXValue), then reports the AX result, a read-back, latency,
// and whether the frontmost app changed. Posts no keyboard/mouse events.
//
// Safety: dry-run unless --live. Only acts inside a window whose title
// contains "handcuffs-spike", or (for --set) on a field whose current text
// starts with it. Never touches secure fields. Only prints values of the
// marked target itself.
//
// Run: swift spikes/background/probe_act.swift App --press "Button label" [--live]
//      swift spikes/background/probe_act.swift App --set "new text" [--live]

import AppKit
import ApplicationServices

let marker = "handcuffs-spike"

func attr(_ el: AXUIElement, _ name: String) -> CFTypeRef? {
    var value: CFTypeRef?
    return AXUIElementCopyAttributeValue(el, name as CFString, &value) == .success ? value : nil
}
func str(_ el: AXUIElement, _ name: String) -> String { attr(el, name) as? String ?? "" }
func label(_ el: AXUIElement) -> String {
    for k in [kAXTitleAttribute, kAXDescriptionAttribute, kAXValueAttribute] {
        let s = str(el, k); if !s.isEmpty { return s }
    }
    return ""
}
func settable(_ el: AXUIElement, _ name: String) -> Bool {
    var ok = DarwinBoolean(false)
    return AXUIElementIsAttributeSettable(el, name as CFString, &ok) == .success && ok.boolValue
}
func actionNames(_ el: AXUIElement) -> [String] {
    var names: CFArray?
    guard AXUIElementCopyActionNames(el, &names) == .success, let list = names as? [String] else { return [] }
    return list
}
func ms(since t0: DispatchTime) -> Double {
    Double(DispatchTime.now().uptimeNanoseconds - t0.uptimeNanoseconds) / 1e6
}

// Depth-first search; visible rows only for tables (see background.md, finding 7).
func find(_ el: AXUIElement, depth: Int = 0, _ match: (AXUIElement, String) -> Bool) -> AXUIElement? {
    let role = str(el, kAXRoleAttribute)
    if role == "AXSecureTextField" { return nil }
    if match(el, role) { return el }
    let key = role == kAXTableRole || role == kAXOutlineRole ? kAXVisibleRowsAttribute : kAXChildrenAttribute
    guard depth < 40, let kids = attr(el, key) as? [AXUIElement] else { return nil }
    for k in kids { if let hit = find(k, depth: depth + 1, match) { return hit } }
    return nil
}

let args = Array(CommandLine.arguments.dropFirst())
func opt(_ name: String) -> String? {
    guard let i = args.firstIndex(of: name), i + 1 < args.count else { return nil }
    return args[i + 1]
}
let live = args.contains("--live")
let pressLabel = opt("--press"), newText = opt("--set")
guard let appName = args.first, !appName.hasPrefix("--"), (pressLabel == nil) != (newText == nil) else {
    print("usage: probe_act.swift App (--press LABEL | --set TEXT) [--live]"); exit(64)
}
guard AXIsProcessTrusted() else { print("NOT TRUSTED"); exit(2) }
guard let app = NSWorkspace.shared.runningApplications.first(where: { $0.localizedName == appName }) else {
    print("app not running: \(appName)"); exit(1)
}

let ax = AXUIElementCreateApplication(app.processIdentifier)
AXUIElementSetMessagingTimeout(ax, 1.0)
let windows = attr(ax, kAXWindowsAttribute) as? [AXUIElement] ?? []
if windows.isEmpty { print("no windows on this Space for \(appName)"); exit(1) }

var target: AXUIElement?
var authorisedBy = ""
for w in windows {
    let markedWindow = str(w, kAXTitleAttribute).contains(marker)
    if let wanted = pressLabel {
        guard markedWindow else { continue }
        target = find(w) { el, _ in label(el) == wanted && actionNames(el).contains(kAXPressAction) }
        authorisedBy = "window title"
    } else {
        target = find(w) { el, role in
            let editable = [kAXTextFieldRole, kAXTextAreaRole, "AXSearchField", "AXComboBox"].contains(role)
                || str(el, "AXRoleDescription") == "text entry area"
            return editable && settable(el, kAXValueAttribute)
                && (markedWindow || str(el, kAXValueAttribute).hasPrefix(marker))
        }
        authorisedBy = markedWindow ? "window title" : "field prefix"
    }
    if target != nil { break }
}

guard let el = target else {
    print("REFUSED/NOT FOUND: no matching element inside a '\(marker)' target in \(appName)"); exit(1)
}
let frontBefore = NSWorkspace.shared.frontmostApplication?.localizedName ?? "?"
print("app: \(appName)  role: \(str(el, kAXRoleAttribute))  authorised by: \(authorisedBy)")
print("target is frontmost: \(frontBefore == appName)  (frontmost: \(frontBefore))")

if !live {
    print("DRY RUN: would \(pressLabel != nil ? "press '\(pressLabel!)'" : "set text to '\(newText!)'"). Add --live to act.")
    exit(0)
}

let t0 = DispatchTime.now()
let err: AXError
if let _ = pressLabel {
    err = AXUIElementPerformAction(el, kAXPressAction as CFString)
} else {
    err = AXUIElementSetAttributeValue(el, kAXValueAttribute as CFString, newText! as CFString)
}
let actMs = ms(since: t0)
Thread.sleep(forTimeInterval: 0.5) // let the app react before reading back
let frontAfter = NSWorkspace.shared.frontmostApplication?.localizedName ?? "?"
print(String(format: "AX result: %d  call ms: %.1f", err.rawValue, actMs))
if let t = newText { print("read-back matches: \(str(el, kAXValueAttribute) == t)") }
print("frontmost after: \(frontAfter)  focus stolen: \(frontAfter != frontBefore)")
