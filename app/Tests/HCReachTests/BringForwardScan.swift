import Foundation

/// The F052 static checks (contract "Static checks", Rev 2 items 1 and 6), as pure functions over files so
/// planted bypasses can be fed in. Uses the shared `SwiftSource` lexer (a symlink to HCInputTests').
/// app/Sources is scanned with comments stripped and **string text kept**: a token in a string is a hit.
/// Every token is spelled in pieces where a raw-text check could see it in this file.
enum BringForwardScan {
    static let activator = "Real" + "Activator"
    static let frontmost = "Real" + "Frontmost"
    static let activatorPath = "HCReach/\(activator).swift"
    static let frontmostPath = "HCReach/\(frontmost).swift"
    /// Rev 7: the per-app `AXFrontmost` reader, the only file that may name that attribute (read only).
    static let appFront = "Real" + "AppFront"
    static let appFrontPath = "HCReach/\(appFront).swift"
    static let frontmostAttribute = "kAXFrontmost" + "Attribute"
    static let probePath = "HCReach/ActivationProbe.swift"
    static let toolMain = "hc-bring-check/main.swift"
    /// fix-f053-activation: the probe-only rungs' one file (test tooling, never linked into the client).
    static let probeOnlyType = "ProbeOnly" + "Rungs"
    static let probeOnlyPath = "hc-bring-check/\(probeOnlyType).swift"
    /// What that file alone may name, once each.
    static let probeOnlyTokens = [
        "kAXFrontmost" + "Attribute", "AXUIElementSet" + "AttributeValue", "open" + "Application",
    ]
    /// ADR 0024 amendment (human 2026-12-22): the production Accessibility rung's one file and what it alone
    /// may name, once each.
    static let axRaise = "Real" + "AXRaise"
    static let axRaisePath = "HCReach/\(axRaise).swift"
    static let axRaiseTokens = [
        "kAXFrontmost" + "Attribute", "AXUIElementSet" + "AttributeValue", "AXUIElementPerform" + "Action",
        "kAXRaise" + "Action",
    ]
    /// reach-any (ADR 0070): each window step's one file and the one token it alone may name, once.
    static let windowPins: [(path: String, token: String)] = [
        ("HCReach/Real" + "Unhide.swift", "un" + "hide("),
        ("HCReach/RealAX" + "Unminimize.swift", "AXUIElementSet" + "AttributeValue"),
        ("HCReach/Real" + "Reopen.swift", "open" + "Application"),
    ]
    /// Only the composite may name the three step types, and only the client wiring may build the composite.
    static let windowSteps = ["Real" + "Unhide", "RealAX" + "Unminimize", "Real" + "Reopen"]
    static let windowRepair = "Real" + "WindowRepair"
    static let windowRepairPath = "HCReach/\(windowRepair).swift"
    /// Slice 2's production wiring (contract "Where it lives").
    static let wiringPath = "HCClient/BringForwardWiring.swift"
    /// F049: the act path's real wiring and ClientApp read the frontmost pid through the real reader's `ax()`.
    static let actWiringPath = "HCClient/ActWiring.swift"
    static let clientAppPath = "HCClient/ClientApp.swift"
    /// vision-core (ADR 0075): the computer-use wiring reads the frontmost pid through the real reader's `ax()`.
    static let cuWiringPath = "HCClient/CuWiring.swift"
    /// F180: the task bar's read-only workspace adapter (one frontmost read).
    static let taskBarWorkspacePath = "HCMenuBar/NSTaskWorkspace.swift"

    /// Settings writes, subprocesses, scripting and other side doors (test step 4, Rev 2 item 6).
    static let settings = [
        "CFPreferencesSet", "CFPreferencesAppSynchronize", "CFPreferencesSynchronize", "UserDefaults",
        "NSUserDefaults", "setPersistentDomain", "NSTask", "posix_spawn", "system(", "popen", "NSAppleScript",
        "osascript", "SMAppService", "AuthorizationCreate", "CGSSet", "SLSSet", "dlopen", "dlsym",
        "@_silgen_name", "LSOpen", "LSSet", "AESend", "NSAppleEventDescriptor", "SBApplication",
        "ScriptingBridge", "execv", "fork(", "openURL", "NSSelectorFromString", "perform(", "setValue(",
    ]
    /// Matched as whole words only (`ProcessInfo` is another word).
    static let words = ["defaults", "Process", "NSApp"]
    /// Other ways to move focus or windows (contract rule 2).
    static let moves = [
        "openApplication", "launchApplication", "NSWorkspace.shared.open", "unhide(", ".hide(",
        "kAXRaiseAction",
        "kAXFrontmostAttribute", "AXUIElementSetAttributeValue", "AXUIElementPerformAction",
        "activateIgnoringOtherApps", "activateAllWindows", "yieldActivation", "CGEvent", "terminate(",
        "forceTerminate",
    ]
    static let activateFrom = "activate(" + "from:"
    static let activateOptions = "activate(" + "options:"
    static let systemWide = "AXUIElement" + "CreateSystemWide"
    /// The NSWorkspace frontmost source: only the frontmost reader's `report()` (the probe's comparison) may read it.
    static let workspaceFront = "frontmost" + "Application"
    static let reportHead = "publicfuncreport()->FrontmostReport{"
    static let setTimeout = "AXUIElement" + "SetMessagingTimeout"

    /// Any file of the manual tool (its main and helpers).
    static func isTool(_ path: String) -> Bool { path.hasPrefix("hc-bring-check/") }

    /// HCReach, the tool, and the HCClient bring-forward files.
    static func inScope(_ path: String) -> Bool {
        path.hasPrefix("HCReach/") || path.hasPrefix("hc-bring-check/")
            || (path.hasPrefix("HCClient/BringForward") && path.hasSuffix(".swift"))
    }

    /// `token` preceded by no identifier character when it starts with one (so `systemUptime` is not
    /// `system(`), and, for `whole` words, followed by none either (`ProcessInfo` is not `Process`). Whitespace
    /// and line breaks are allowed between its characters (`system (` and `NSWorkspace.shared\n.open` hit).
    static func names(_ code: String, _ token: String, whole: Bool = false) -> Bool {
        let escaped = token.map { NSRegularExpression.escapedPattern(for: String($0)) }.joined(
            separator: #"\s*"#)
        let ident: (Character?) -> Bool = { $0.map { $0.isLetter || $0.isNumber || $0 == "_" } ?? false }
        let lead = ident(token.first) ? "(^|[^A-Za-z0-9_])" : ""
        let trail = whole && ident(token.last) ? "(?![A-Za-z0-9_])" : ""
        return code.contains(try! Regex(lead + escaped + trail))
    }

    static func count(_ code: String, _ token: String) -> Int {
        code.components(separatedBy: token).count - 1
    }

    /// Every `frontmostApplication` in the squeezed file lies inside the `report()` body (from its head to the
    /// next `func`).
    static func onlyInReport(_ squeezed: String) -> Bool {
        guard let head = squeezed.range(of: reportHead) else { return false }
        let bodyEnd = squeezed[head.upperBound...].range(of: "func")?.lowerBound ?? squeezed.endIndex
        let body = squeezed[head.upperBound..<bodyEnd]
        return count(String(body), workspaceFront) == count(squeezed, workspaceFront)
    }

    /// The probe-only rungs are named only inside the manual tool (never the client, HCReach or the app).
    static func probeOnlyHits(_ files: [SourceFile]) -> [String] {
        files.filter {
            !isTool($0.path) && SwiftSource.code($0.text, keepStrings: true).contains(probeOnlyType)
        }
        .map { "\($0.path): \(probeOnlyType)" }
    }

    /// Hits in app/Sources (paths relative to app/Sources).
    static func sourceHits(_ files: [SourceFile]) -> [String] {
        var hits: [String] = []
        for file in files {
            let code = SwiftSource.code(file.text, keepStrings: true)
            let squeezed = SwiftSource.squeezed(file.text, keepStrings: true)
            func hit(_ what: String) { hits.append("\(file.path): \(what)") }
            if inScope(file.path) {
                for token in settings + moves
                where names(code, token) && !(token == frontmostAttribute && file.path == appFrontPath) {
                    let probeOnly = file.path == probeOnlyPath && probeOnlyTokens.contains(token)
                    if probeOnly && count(code, token) == 1 { continue }
                    let raise = file.path == axRaisePath && axRaiseTokens.contains(token)
                    if raise && count(code, token) == 1 { continue }
                    let pinned = windowPins.contains { $0.path == file.path && $0.token == token }
                    if pinned && count(code, token) == 1 { continue }
                    hit(token)
                }
                for token in words where names(code, token, whole: true) { hit(token) }
            }
            for token in [activateFrom, activateOptions] where squeezed.contains(token) {
                if file.path != activatorPath || count(squeezed, token) != 1 { hit(token) }
            }
            if file.path == activatorPath, squeezed.contains(try! Regex(#"options:(?!\[\])"#)) {
                hit("options: not []")
            }
            // F180 (ADR 0036): the menu-bar app's task bar reads the frontmost app once, read-only, to name its
            // target; it is a separate process with no bring-forward path (G-A1), and exactly one read.
            let taskBar = file.path == taskBarWorkspacePath && count(squeezed, workspaceFront) == 1
            if squeezed.contains(workspaceFront), !taskBar {
                if file.path != frontmostPath || !onlyInReport(squeezed) { hit(workspaceFront) }
            }
            if squeezed.contains(systemWide) {
                // 2026-12-25: the click point's owner (pid only, read-only, its own deadline, no global timeout)
                if file.path != frontmostPath && file.path != "HCAccess/RealAXPoint" + "Owner.swift" {
                    hit(systemWide)
                }
                if squeezed.contains(setTimeout) { hit("\(setTimeout) with \(systemWide)") }
            }
            if !file.path.hasPrefix("HCReachTestSupport/") {
                // The probe drives the seam; the real activator only forwards `report()` to its reader.
                if squeezed.contains(".probe(pid:"), file.path != probePath { hit(".probe(pid:") }
                if squeezed.contains(".report()"), ![probePath, activatorPath].contains(file.path) {
                    hit(".report()")
                }
            }
            if squeezed.contains("ActivationProbe("), file.path != toolMain { hit("ActivationProbe(") }
            // The engine is built only by the client wiring and the manual tool (contract "Entry pin").
            if squeezed.contains("BringForward("), ![wiringPath, toolMain].contains(file.path) {
                hit("BringForward(")
            }
            if !inScope(file.path), names(code, frontmostAttribute) { hit(frontmostAttribute) }
            if code.contains(appFront),
                ![appFrontPath, activatorPath, wiringPath].contains(file.path) && !isTool(file.path)
            {
                hit(appFront)
            }
            if code.contains(axRaise), ![axRaisePath, activatorPath].contains(file.path) { hit(axRaise) }
            for step in windowSteps where names(code, step, whole: true) {
                if ![windowRepairPath, "HCReach/\(step).swift"].contains(file.path) { hit(step) }
            }
            if names(code, windowRepair, whole: true), ![windowRepairPath, wiringPath].contains(file.path) {
                hit(windowRepair)
            }
            if code.contains(activator), ![activatorPath, wiringPath].contains(file.path), !isTool(file.path)
            {
                hit(activator)
            }
            // F049: the act path reads the frontmost pid (row 11) and each observation's step start.
            if code.contains(frontmost),
                ![frontmostPath, activatorPath, wiringPath, actWiringPath, clientAppPath, cuWiringPath]
                    .contains(file.path)
                    && !isTool(file.path)
            {
                hit(frontmost)
            }
        }
        return hits
    }
}
