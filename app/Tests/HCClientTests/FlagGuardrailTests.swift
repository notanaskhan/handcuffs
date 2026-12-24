import Foundation
import Testing

/// F065 static checks (contract "Guardrails", Rev 2 item 9): the one AX write lives in one file.
/// app/Sources: comments stripped, string text kept (a token in a string counts). app/Tests: comments and
/// string text stripped; banned tokens are spelled in pieces here, so no allow-list is needed.
enum FlagScan {
    static let setCall = "AXUIElement" + "SetAttributeValue"
    static let attribute = "AXManual" + "Accessibility"
    /// ADR 0082 (the browser trial's option a): Chromium's flag, held to the same one-file rule.
    static let enhanced = "AXEnhanced" + "UserInterface"
    static let realName = "Real" + "AXFlagBackend"
    static let realPath = "HCAccess/\(realName).swift"
    /// F049: the act path's one AX write (`kAXSelectedText`), ADR 0033.
    static let editPath = "HCAccess/RealAXEditBackend.swift"
    static let fixturePath = "ElectronLikeFixture/ElectronLike.swift"
    static let banned = [
        "AXIsProcessTrusted" + "WithOptions",
        "kAXTrustedCheck" + "OptionPrompt",
    ]
    static let bannedInFlagFile = [
        "AXUIElementCreate" + "SystemWide", "AXUIElement" + "PerformAction", "kAXRaise" + "Action",
        "CG" + "Event",
        "pr" + "int(",
    ]
    static let detectBanned = [
        "Bun" + "dle(", "dl" + "open", "Pro" + "cess(", "posix_" + "spawn", "contents" + "Of",
        "File" + "Handle", "op" + "en(",
    ]

    /// Paths in `files` (Sources text, strings kept) that mention `token`.
    static func hits(_ token: String, _ files: [SourceFile], keepStrings: Bool = true) -> [String] {
        files.filter { SwiftSource.code($0.text, keepStrings: keepStrings).contains(token) }.map(\.path)
    }

    /// The contents of every run of plain string literals joined by `+` (`"a" + "b" +\n "c"` → `abc`), in
    /// code with comments stripped.
    static func joinedLiterals(_ text: String) -> [String] {
        let code = SwiftSource.code(text, keepStrings: true)
        let run = try! Regex(#""[^"\n]*"(\s*\+\s*"[^"\n]*")+"#)
        return code.matches(of: run).map { match in
            code[match.range].matches(of: try! Regex(#""([^"\n]*)""#)).map { piece in
                String(code[piece.range].dropFirst().dropLast())
            }.joined()
        }
    }

    /// Every rule over the Sources tree; empty when clean.
    static func violations(_ files: [SourceFile]) -> [String] {
        var found: [String] = []
        let set = hits(setCall, files)
        // fix-f053-activation: the manual tool's probe-only file makes one AX write (kAXFrontmostAttribute);
        // never linked into the client (BringForwardScan pins it).
        let probeOnly = "hc-bring-check/ProbeOnly" + "Rungs.swift"
        // ADR 0024 amendment (human 2026-12-22): bring-forward's one write, AXFrontmost on the target app.
        let raise = "HCReach/RealAX" + "Raise.swift"
        // reach-any (ADR 0070): bring-forward's un-minimize, AXMinimized to false on the target's window.
        let unminimize = "HCReach/RealAX" + "Unminimize.swift"
        // pointer-click (ADR 0071): the click ladder's one write, kAXSelected to true on a row or cell.
        let select = "HCAccess/RealAX" + "SelectBackend.swift"
        // sys-controls (ADR 0078): the window tool's one write call, on the target app's focused window only,
        // of position, size, minimized (true) or full screen.
        let window = "HCClient/CuWindow" + "AX.swift"
        if set.filter({ ![probeOnly, raise, unminimize, select, window].contains($0) }).sorted() != [
            editPath, realPath,
        ] {
            found.append("set call in \(set)")
        }
        for file in files where file.path == select {
            let squeezed = SwiftSource.squeezed(file.text, keepStrings: true)
            let write = setCall + "(handle.element,kAXSelected" + "AttributeasCFString,kCFBooleanTrue)"
            if squeezed.components(separatedBy: setCall).count != 2 || !squeezed.contains(write) {
                found.append("select file: one set, of AXSelected to true")
            }
        }
        for file in files where file.path == window {
            let squeezed = SwiftSource.squeezed(file.text, keepStrings: true)
            let writes = squeezed.components(separatedBy: "write(window,").dropFirst().map {
                $0.prefix(while: { $0 != "," })
            }
            let allowed: Set<Substring> = [
                "kAXPosition" + "AttributeasCFString", "kAXSize" + "AttributeasCFString",
                "kAXMinimized" + "AttributeasCFString", "fullScreenasCFString",
            ]
            if squeezed.components(separatedBy: setCall).count != 2
                || !squeezed.contains(setCall + "(window,attribute,value)")
                || writes.count != 4 || Set(writes) != allowed
                || !squeezed.contains("letfullScreen=\"AXFull" + "Screen\"")
                || !squeezed.contains("write(window,kAXMinimized" + "AttributeasCFString,kCFBooleanTrue)")
            {
                found.append("window file: one set call, of position, size, minimized (true) or full screen")
            }
        }
        for file in files where file.path == unminimize {
            let squeezed = SwiftSource.squeezed(file.text, keepStrings: true)
            let write = setCall + "(window,kAXMinimized" + "AttributeasCFString,kCFBooleanFalse)"
            if squeezed.components(separatedBy: setCall).count != 2 || !squeezed.contains(write) {
                found.append("unminimize file: one set, of AXMinimized to false")
            }
        }
        for file in files where file.path == raise {
            let squeezed = SwiftSource.squeezed(file.text, keepStrings: true)
            if squeezed.components(separatedBy: setCall).count != 2
                || !squeezed.contains(setCall + "(app,kAXFrontmost" + "AttributeasCFString,kCFBooleanTrue)")
            {
                found.append("raise file: one set, of AXFrontmost to true")
            }
        }
        for file in files where file.path == probeOnly {
            if SwiftSource.code(file.text, keepStrings: true).components(separatedBy: setCall).count > 2 {
                found.append("probe-only file: more than one set")
            }
        }
        // F049/F058/F060: the edit backend sets exactly kAXSelectedText, kAXSelectedTextRange and kAXFocused (true),
        // once each; never
        // the value or the flag attribute (checked below too).
        for file in files where file.path == editPath {
            let code = SwiftSource.code(file.text, keepStrings: true)
            // F060 focus-first (keystroke-typing): the third, kAXFocused to true only.
            if code.components(separatedBy: setCall).count != 4 {
                found.append("edit file: not exactly three sets")
            }
            if !code.contains("kAXSelectedTextAttribute as CFString, text")
                || !code.contains("kAXSelectedTextRangeAttribute as CFString, value")
                || !code.contains("kAXFocusedAttribute as CFString, kCFBooleanTrue")
                || code.contains("kCFBooleanFalse")
            {
                found.append("edit file sets another")
            }
            if code.contains("kAXValueAttribute as CFString,") { found.append("edit file sets the value") }
        }
        let attr = hits(attribute, files)
        if !Set(attr).isSubset(of: [realPath, fixturePath]) || !attr.contains(realPath) {
            found.append("attribute in \(attr)")
        }
        let enhancedHits = hits(enhanced, files)
        if enhancedHits != [realPath] { found.append("enhanced attribute in \(enhancedHits)") }
        if hits(setCall, files.filter { $0.path == fixturePath }).count > 0 { found.append("fixture writes") }
        for token in banned where !hits(token, files).isEmpty {
            found.append("\(token) in \(hits(token, files))")
        }
        let flagFile = files.filter { $0.path == realPath }
        for token in bannedInFlagFile where !hits(token, flagFile).isEmpty {
            found.append("\(token) in flag file")
        }
        let named = Set(hits(realName, files))
        let allowed: Set<String> = [realPath, "HCClient/ClientApp.swift", "hc-ax-probe-check/main.swift"]
        if !named.isSubset(of: allowed) {
            found.append("real backend named in \(named.subtracting(allowed))")
        }
        // Security review LOW 3: no symbol lookup next to the write, and no attribute name assembled from
        // string pieces anywhere but the real backend.
        let near = files.filter {
            ["HCClient/", "HCAccess/", "hc-ax-probe-check/"].contains(where: $0.path.hasPrefix)
        }
        for token in ["dl" + "open", "dl" + "sym"] where !hits(token, near).isEmpty {
            found.append("\(token) in \(hits(token, near))")
        }
        let split = try! Regex(
            #""[^"\n]*(AXManual|Accessibility|AXEnhanced|UserInterface)[^"\n]*"\s*\+|\+\s*"[^"\n]*(AXManual|Accessibility|AXEnhanced|UserInterface)"#
        )
        for file in files
        where file.path != realPath && SwiftSource.code(file.text, keepStrings: true).contains(split) {
            found.append("split attribute name in \(file.path)")
        }
        // Evaluator: adjacent literals joined by `+` (across line breaks) are concatenated and checked whole.
        for file in files
        where file.path != realPath
            && joinedLiterals(file.text).contains(where: { $0.contains(attribute) || $0.contains(enhanced) })
        {
            found.append("assembled attribute name in \(file.path)")
        }
        let detect = files.filter { $0.path == "HCClient/ElectronDetect.swift" }
        for token in detectBanned where !hits(token, detect).isEmpty { found.append("\(token) in detect") }
        return found
    }
}

extension HCClientTests {
    static var appSources: URL { ClientPaths.app.appendingPathComponent("Sources") }
    static var appTests: URL { ClientPaths.app.appendingPathComponent("Tests") }

    @Test func theAXWriteLivesInOneFile() throws {
        let files = try SwiftSource.files(under: Self.appSources)
        #expect(files.contains { $0.path == FlagScan.realPath })
        #expect(FlagScan.violations(files).isEmpty, "\(FlagScan.violations(files))")
        let tests = try SwiftSource.files(under: Self.appTests)
        for token in [FlagScan.setCall, FlagScan.realName] {
            #expect(FlagScan.hits(token, tests, keepStrings: false).isEmpty, "\(token)")
        }
    }

    @Test func theRealFlagBackendMakesOnlyTheContractedCalls() throws {
        let files = try SwiftSource.files(under: Self.appSources)
        let real = try #require(files.first { $0.path == FlagScan.realPath })
        let code = SwiftSource.squeezed(real.text, keepStrings: true)
        for token in [
            "AXUIElementCreateApplication(", "AXUIElementSetMessagingTimeout(", "kCFBooleanTrue",
            "kCFBooleanFalse",
            "AXIsProcessTrusted()",
        ] {
            #expect(code.contains(token), "\(token)")
        }
        let imports = real.text.split(separator: "\n").filter { $0.hasPrefix("import ") }.map(String.init)
        #expect(imports == ["import ApplicationServices", "import Foundation"])
    }

    @Test func theFlagSeamHasExactlyThreeRequirements() throws {
        let url = Self.appSources.appendingPathComponent("HCAccess/AXFlagBackend.swift")
        let code = SwiftSource.code(try String(contentsOf: url, encoding: .utf8))
        let body = try #require(code.components(separatedBy: "protocol AXFlagBackend").last)
        let funcs = body.components(separatedBy: "func ").dropFirst().map { $0.prefix(while: { $0 != "(" }) }
        #expect(funcs == ["isTrusted", "set", "isOn"])  // ADR 0082: one closed flag enum, no attribute name
    }

    @Test func plantedFlagBypassesAreCaught() throws {
        let files = try SwiftSource.files(under: Self.appSources)
        func with(_ path: String, _ text: String) -> [SourceFile] {
            files.filter { $0.path != path } + [SourceFile(path: path, text: text)]
        }
        let real = try #require(files.first { $0.path == FlagScan.realPath })
        let planted: [[SourceFile]] = [
            with("HCClient/Planted.swift", "let x = \(FlagScan.setCall)(a, b, c)"),
            with("HCClient/Nested/Deep/Planted.swift", "let x = \"\(FlagScan.banned[0])\""),
            with("HCClient/Planted2.swift", "let x = \"\(FlagScan.enhanced)\""),
            with("HCClient/Split2.swift", "let a = \"AXEnhanced\" + \"UserInterface\""),
            with(FlagScan.realPath, real.text + "\nlet r = k" + "AXRaiseAction"),
            with("HCClient/ElectronDetect.swift", "let b = Bun" + "dle(path: p)"),
            with("HCClient/Other.swift", "let r = \(FlagScan.realName)()"),
            // Security review LOW 3: symbol lookup and a split attribute name.
            with("HCClient/Lookup.swift", "let h = dl" + "open(nil, 0)"),
            with("HCAccess/Lookup.swift", "let s = dl" + "sym(h, name)"),
            with("HCClient/Split.swift", "let a = \"AXManual\" + \"Accessibility\""),
            with("HCAccess/Split.swift", "let a = \"AXMan\" + \"ualAccessibility\""),
            // Evaluator: four pieces, none holding a whole fragment.
            with("HCClient/Four.swift", "let a = \"AXMa\"+\"nual\"+\"Acce\"+\"ssibility\""),
            with(
                "ElectronLikeFixture/Four.swift", "let a = \"AXMa\" + \"nual\" +\n \"Acce\" + \"ssibility\""),
        ]
        for tree in planted { #expect(!FlagScan.violations(tree).isEmpty) }
        let comment = with("HCClient/Commented.swift", "/* \(FlagScan.setCall) */ let ok = 1")
        #expect(FlagScan.violations(comment).isEmpty)
    }
}
