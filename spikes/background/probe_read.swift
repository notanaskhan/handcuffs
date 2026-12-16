// Spike (throwaway): read-only Accessibility probe.
// For each running app with a window, walks its AX tree and reports how
// usable it is for element-based actions: element count, actionable
// elements, text fields, and how long the walk takes.
// Prints counts and roles only — never titles or values — so no personal
// content from the user's apps ends up in logs. Secure fields are never read.
// Posts no input. Run: swift spikes/background/probe_read.swift [--roles] [AppName ...]
// --roles also prints the top roles per app (counts only).
// --visible walks only on-screen rows of tables/outlines (kAXVisibleRows).

import AppKit
import ApplicationServices

let maxDepth = 40
let maxElements = 5000

func attr(_ el: AXUIElement, _ name: String) -> CFTypeRef? {
    var value: CFTypeRef?
    return AXUIElementCopyAttributeValue(el, name as CFString, &value) == .success ? value : nil
}

func actions(_ el: AXUIElement) -> [String] {
    var names: CFArray?
    guard AXUIElementCopyActionNames(el, &names) == .success, let list = names as? [String] else { return [] }
    return list
}

struct Stats {
    var elements = 0, pressable = 0, textFields = 0, secure = 0, withName = 0, maxDepthSeen = 0
    var truncated = false
    var roles: [String: Int] = [:]
}

func walk(_ el: AXUIElement, depth: Int, _ s: inout Stats) {
    if s.elements >= maxElements { s.truncated = true; return }
    s.elements += 1
    s.maxDepthSeen = max(s.maxDepthSeen, depth)
    let role = attr(el, kAXRoleAttribute) as? String ?? "?"
    s.roles[role, default: 0] += 1
    if role == "AXSecureTextField" { s.secure += 1; return } // never inspect further
    if role == kAXTextFieldRole || role == kAXTextAreaRole || role == "AXSearchField" { s.textFields += 1 }
    if actions(el).contains(kAXPressAction) { s.pressable += 1 }
    // Only check that a label exists; don't keep or print it.
    for key in [kAXTitleAttribute, kAXDescriptionAttribute] {
        if let t = attr(el, key) as? String, !t.isEmpty { s.withName += 1; break }
    }
    let isTable = role == kAXTableRole || role == kAXOutlineRole
    let key = visibleOnly && isTable ? kAXVisibleRowsAttribute : kAXChildrenAttribute
    guard depth < maxDepth, let kids = attr(el, key) as? [AXUIElement] else { return }
    for k in kids { walk(k, depth: depth + 1, &s) }
}

guard AXIsProcessTrusted() else {
    print("NOT TRUSTED: grant Accessibility to your terminal app in System Settings > Privacy & Security > Accessibility, then re-run.")
    exit(2)
}

let showRoles = CommandLine.arguments.contains("--roles")
let visibleOnly = CommandLine.arguments.contains("--visible")
let wanted = Set(CommandLine.arguments.dropFirst().filter { !$0.hasPrefix("--") })
let apps = NSWorkspace.shared.runningApplications.filter {
    $0.activationPolicy == .regular && (wanted.isEmpty || wanted.contains($0.localizedName ?? ""))
}
let frontmost = NSWorkspace.shared.frontmostApplication?.localizedName ?? "?"
print("frontmost before: \(frontmost)")
print(String(format: "%-24@ %6@ %8@ %6@ %6@ %6@ %5@ %9@", "app" as NSString, "elems" as NSString, "pressable" as NSString,
             "text" as NSString, "secure" as NSString, "named%" as NSString, "depth" as NSString, "walk ms" as NSString))
for app in apps.sorted(by: { ($0.localizedName ?? "") < ($1.localizedName ?? "") }) {
    let ax = AXUIElementCreateApplication(app.processIdentifier)
    AXUIElementSetMessagingTimeout(ax, 1.0)
    var s = Stats()
    let t0 = DispatchTime.now()
    if let windows = attr(ax, kAXWindowsAttribute) as? [AXUIElement] {
        for w in windows { walk(w, depth: 0, &s) }
    }
    let ms = Double(DispatchTime.now().uptimeNanoseconds - t0.uptimeNanoseconds) / 1e6
    let named = s.elements > 0 ? 100 * s.withName / s.elements : 0
    let name = (app.localizedName ?? "?") + (s.truncated ? "*" : "")
    print(String(format: "%-24@ %6d %8d %6d %6d %5d%% %5d %9.1f", name as NSString, s.elements, s.pressable,
                 s.textFields, s.secure, named, s.maxDepthSeen, ms))
    if showRoles {
        let top = s.roles.sorted { $0.value > $1.value }.prefix(6).map { "\($0.key)=\($0.value)" }
        print("    roles: " + top.joined(separator: " "))
    }
}
print("frontmost after:  \(NSWorkspace.shared.frontmostApplication?.localizedName ?? "?")")
print("(* = truncated at \(maxElements) elements)")
