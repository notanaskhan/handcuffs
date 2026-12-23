import Foundation
import Testing

/// F180 guardrails G-T1…G-T6 (contract § 5.2, Rev 2 R7/R8), source scans with planted meta tests.
@Suite struct TaskBarGuardrailTests {
    static let appTargets = ["HCAppCore", "HCAppUI", "HCMenuBar"]
    static let barFiles: Set<String> = [
        "HCAppCore/TaskBarModel.swift", "HCAppCore/TaskBarViewModel.swift", "HCAppCore/TaskLines.swift",
        "HCAppCore/TaskHistory.swift", "HCAppCore/TaskInput.swift", "HCAppCore/TaskTarget.swift",
        "HCAppCore/SubmitRule.swift", "HCAppCore/TaskRouter.swift", "HCAppCore/TaskIDs.swift",
        "HCAppCore/TaskText.swift", "HCAppCore/Hotkey.swift", "HCAppCore/HotkeyController.swift",
        "HCAppUI/TaskBarPanel.swift", "HCAppUI/TaskBarRenderer.swift", "HCMenuBar/HotkeyCarbon.swift",
        "HCMenuBar/NSTaskWorkspace.swift", "HCMenuBar/TaskBarWiring.swift",
    ]

    static func bar() throws -> [AppSources.File] {
        let files = try AppSources.files(in: appTargets).filter { barFiles.contains($0.path) }
        #expect(files.count == barFiles.count)
        return files
    }

    // --- G-T1: no Live, arm or consent in the bar ----------------------------------------------------------

    static let liveSymbols = ["LiveArming", "arm(", "armed", "consent", "liveCapable", "setLive", "--live"]

    static func liveHits(_ code: String) -> [String] { liveSymbols.filter { code.contains($0) } }

    @Test func gT1NoLiveSymbols() throws {
        for file in try Self.bar() { #expect(Self.liveHits(file.code).isEmpty, "\(file.path)") }
        #expect(Self.liveHits("let x = arm(now)") == ["arm("])  // planted
    }

    // --- G-T2: untrusted text is plain text ---------------------------------------------------------------

    static let richText = [
        "attributedStringValue", "NSAttributedString", "AttributedString(", "markdown", "NSDataDetector",
        "isAutomaticLinkDetectionEnabled", "NSTextView(", "allowsEditingTextAttributes = true",
    ]

    static func richHits(_ code: String) -> [String] { richText.filter { code.contains($0) } }

    @Test func gT2PlainTextOnly() throws {
        for file in try Self.bar() where file.path.hasPrefix("HCAppUI/") {
            #expect(Self.richHits(file.code).isEmpty, "\(file.path)")
        }
        #expect(Self.richHits("label.attributedStringValue = x") == ["attributedStringValue"])  // planted
    }

    // --- G-T3: nothing typed or seen is stored ------------------------------------------------------------

    static let persistence = [
        "UserDefaults", "FileManager", "write(to", "FileHandle", "fopen", "NSKeyedArchiver", "JSONEncoder",
    ]

    @Test func gT3NoPersistence() throws {
        for file in try Self.bar() where file.path != "HCMenuBar/NSTaskWorkspace.swift" {
            for name in Self.persistence { #expect(!file.code.contains(name), "\(file.path) names \(name)") }
        }
        for file in try AppSources.files(in: Self.appTargets) where file.code.contains("UserDefaults") {
            #expect(file.path == "HCMenuBar/NSTaskWorkspace.swift", "\(file.path) touches UserDefaults")
            #expect(file.code.contains("key == Hotkey.defaultsKey"))
        }
        for file in try AppSources.files(in: Self.appTargets) {  // the counting test ids never ship
            #expect(!file.code.contains("CountingIDs"), "\(file.path)")
        }
    }

    // --- G-T4: the shortcut needs no permission ------------------------------------------------------------

    static let monitors = [
        "addGlobalMonitorForEvents", "addLocalMonitorForEvents", "tapCreate", "CGEventTap", "IOHIDManager",
        "IOHIDRequestAccess", "CGRequestListenEventAccess", "CGPreflightListenEventAccess",
        "AXIsProcessTrustedWithOptions",
    ]

    @Test func gT4CarbonOnlyInOneFileAndNoMonitors() throws {
        for file in try AppSources.files(in: Self.appTargets) {
            if file.code.contains("import Carbon") {
                // ADR 0063 amendment: SecureTyping.swift reads Secure Event Input (read-only), nothing else.
                let allowed = ["HCMenuBar/HotkeyCarbon.swift", "HCMenuBar/SecureTyping.swift"]
                #expect(allowed.contains(file.path), "\(file.path) imports Carbon")
            }
            for name in Self.monitors where !OnboardingGuardrailTests.allows(name, in: file.path) {
                #expect(!file.code.contains(name), "\(file.path) names \(name)")
            }
        }
        let carbon = try #require(try Self.bar().first { $0.path == "HCMenuBar/HotkeyCarbon.swift" })
        #expect(
            carbon.code.contains("RegisterEventHotKey(") && carbon.code.contains("UnregisterEventHotKey("))
        #expect(carbon.code.contains("api = HotkeyAPI.carbonRegisterEventHotKey"))
        let secure = try #require(
            try AppSources.files(in: Self.appTargets).first { $0.path == "HCMenuBar/SecureTyping.swift" })
        #expect(secure.code.contains("IsSecureEventInputEnabled()"))
        for call in ["EnableSecureEventInput", "DisableSecureEventInput", "RegisterEventHotKey"] {
            #expect(!secure.code.contains(call), "SecureTyping.swift names \(call)")
        }
    }

    // --- G-T5: nothing activates handcuffs (exact forms; DispatchSource.activate is fine) ------------------

    static let activations = [
        #"NSApp\s*\.\s*activate\b"#, #"NSApplication\s*\.\s*shared\s*\.\s*activate\b"#,
        #"\.activate\(\s*options:"#, #"\bactivateIgnoringOtherApps\b"#,
        #"NSRunningApplication[^\n]*\.activate\b"#,
        #"\bmakeKeyAndOrderFront\b"#,
    ]

    static func activationHits(_ code: String) -> [String] {
        activations.filter { code.range(of: $0, options: .regularExpression) != nil }
    }

    @Test func gT5NoActivation() throws {
        for file in try AppSources.files(in: Self.appTargets) {
            #expect(Self.activationHits(file.code).isEmpty, "\(file.path)")
        }
    }

    @Test(arguments: [
        "NSApp.activate()", "NSApp.activate(ignoringOtherApps: true)", "NSApplication.shared.activate()",
        "app.activate(options: [])", "NSApp.activateIgnoringOtherApps(true)",
        "NSRunningApplication.current.activate()", "panel.makeKeyAndOrderFront(nil)",
    ])
    func gT5PlantedBannedFormsFail(_ code: String) {  // M35
        #expect(!Self.activationHits(code).isEmpty)
    }

    @Test func gT5DispatchSourceActivatePasses() {  // M35: not a plain "activate" ban
        #expect(
            Self.activationHits("let source = DispatchSource.makeReadSource(); source.activate()").isEmpty)
    }

    // --- G-T6: no logging in the bar ----------------------------------------------------------------------

    static let logging = ["print(", "NSLog", "os_log", "Logger(", "FileHandle.standardError"]

    @Test func gT6NoLogging() throws {
        for file in try Self.bar() {
            for name in Self.logging { #expect(!file.code.contains(name), "\(file.path) names \(name)") }
        }
    }

    // --- R8: the non-activating mask is set in the designated init only -----------------------------------

    @Test func theMaskIsNeverChangedAfterInit() throws {  // M38
        for file in try AppSources.files(in: ["HCAppUI", "HCMenuBar"]) {
            #expect(!file.code.contains("styleMask ="), "\(file.path)")
            #expect(!file.code.contains("styleMask.insert"), "\(file.path)")
            #expect(!file.code.contains("styleMask.formUnion"), "\(file.path)")
        }
        let panel = try #require(try Self.bar().first { $0.path == "HCAppUI/TaskBarPanel.swift" })
        #expect(panel.code.contains("styleMask: Self.styleMask"))
        #expect(panel.code.contains("[.nonactivatingPanel, .titled, .fullSizeContentView]"))
    }
}
