import Foundation
import Testing

/// F052 test step 4 ("no defaults write / settings APIs in HCReach") and the activation pins, on the real
/// tree, plus planted bypasses (contract "Static checks", Rev 2 items 1 and 6).
extension HCReachTests {
    static let allSources = ReachPaths.app.appendingPathComponent("Sources")

    private static func hits(_ text: String, path: String = "HCReach/Planted.swift") -> [String] {
        BringForwardScan.sourceHits([SourceFile(path: path, text: text)])
    }

    @Test func theRealTreeHasNoBringForwardHits() throws {
        let files = try SwiftSource.files(under: Self.allSources)
        #expect(files.contains { $0.path == BringForwardScan.activatorPath })
        #expect(files.contains { $0.path == BringForwardScan.frontmostPath })
        #expect(files.contains { $0.path == BringForwardScan.toolMain })
        #expect(files.contains { $0.path.hasPrefix("HCReach/") && $0.path.split(separator: "/").count == 2 })
        #expect(BringForwardScan.sourceHits(files) == [])
    }

    @Test func theActivatorCallsEachRungExactlyOnceWithEmptyOptions() throws {
        let files = try SwiftSource.files(under: Self.allSources)
        let activator = try #require(files.first { $0.path == BringForwardScan.activatorPath })
        let squeezed = SwiftSource.squeezed(activator.text, keepStrings: true)
        #expect(BringForwardScan.count(squeezed, "activate(from:") == 1)
        #expect(BringForwardScan.count(squeezed, "activate(options:[])") == 1)
        #expect(squeezed.contains("activate(from:source,options:[])"))
    }

    /// Evaluator LOW: the engine's frontmost fact is the AX reader, and NSWorkspace's answer is read only for
    /// the probe's comparison (ADR 0024 Decision 2).
    @Test func theActivatorForwardsTheAXReaderAndOnlyReportReadsNSWorkspace() throws {
        let files = try SwiftSource.files(under: Self.allSources)
        let activator = try #require(files.first { $0.path == BringForwardScan.activatorPath })
        #expect(
            SwiftSource.squeezed(activator.text).contains("publicfuncfrontmost()->Int32?{reader.ax()}"))
        let reader = try #require(files.first { $0.path == BringForwardScan.frontmostPath })
        let squeezed = SwiftSource.squeezed(reader.text, keepStrings: true)
        #expect(BringForwardScan.count(squeezed, BringForwardScan.workspaceFront) == 1)
        #expect(BringForwardScan.onlyInReport(squeezed))
        let planted =
            "public func ax() -> Int32? { NSWorkspace.shared.frontmostApplication?.processIdentifier }"
        #expect(
            Self.hits(planted, path: BringForwardScan.frontmostPath).contains(
                "\(BringForwardScan.frontmostPath): frontmostApplication"))
        #expect(
            Self.hits("let p = NSWorkspace.shared.frontmostApplication", path: "HCClient/X.swift") == [
                "HCClient/X.swift: frontmostApplication"
            ])
    }

    /// Rev 7: the per-app reader sets its own element's timeout before reading `AXFrontmost`, never the
    /// system-wide one, and the activator forwards it.
    @Test func theAppFrontReaderUsesItsOwnTimeoutAndIsForwarded() throws {
        let files = try SwiftSource.files(under: Self.allSources)
        let reader = try #require(files.first { $0.path == BringForwardScan.appFrontPath })
        let code = SwiftSource.squeezed(reader.text)
        let create = try #require(code.range(of: "AXUIElementCreateApplication(pid)"))
        let timeout = try #require(code.range(of: BringForwardScan.setTimeout + "(app,"))
        let read = try #require(code.range(of: BringForwardScan.frontmostAttribute))
        #expect(create.lowerBound < timeout.lowerBound && timeout.lowerBound < read.lowerBound)
        #expect(!code.contains(BringForwardScan.systemWide))
        #expect(!code.contains("AXUIElementSetAttributeValue"))
        let activator = try #require(files.first { $0.path == BringForwardScan.activatorPath })
        #expect(
            SwiftSource.squeezed(activator.text).contains(
                "publicfuncisFrontmost(pid:Int32)->Bool?{appFront.isFrontmost(pid:pid)}"))
        let attribute = BringForwardScan.frontmostAttribute
        #expect(Self.hits("let a = \(attribute)", path: BringForwardScan.appFrontPath).isEmpty)
        #expect(
            Self.hits("let a = \(attribute)", path: BringForwardScan.frontmostPath) == [
                "\(BringForwardScan.frontmostPath): \(attribute)"
            ])
        #expect(
            Self.hits("let a = \(attribute)", path: "HCAccess/X.swift") == ["HCAccess/X.swift: \(attribute)"])
        let appFront = BringForwardScan.appFront
        #expect(
            Self.hits("let r = \(appFront)()", path: "HCClient/X.swift") == ["HCClient/X.swift: \(appFront)"])
    }

    @Test func theFrontmostReaderNeverSetsATimeout() throws {
        let files = try SwiftSource.files(under: Self.allSources)
        let reader = try #require(files.first { $0.path == BringForwardScan.frontmostPath })
        let code = SwiftSource.squeezed(reader.text)
        #expect(code.contains(BringForwardScan.systemWide + "()"))
        #expect(code.contains("kAXFocusedApplicationAttribute"))
        #expect(!code.contains(BringForwardScan.setTimeout))
    }

    @Test func plantedSettingsWritesAreCaught() {
        #expect(
            Self.hits("CFPreferencesSetAppValue(k, v, d)") == [
                "HCReach/Planted.swift: CFPreferencesSet"
            ])
        #expect(Self.hits(#"let tool = "/usr/bin/defaults""#) == ["HCReach/Planted.swift: defaults"])
        #expect(
            Self.hits("UserDefaults.standard.set(true, forKey: k)").contains(
                "HCReach/Planted.swift: UserDefaults"))
        #expect(
            Self.hits("let p = Process()", path: "hc-bring-check/main.swift") == [
                "hc-bring-check/main.swift: Process"
            ])
        #expect(Self.hits("let n = ProcessInfo.processInfo.systemUptime").isEmpty)
        #expect(Self.hits("/* defaults write */ let x = 1").isEmpty)
        #expect(Self.hits("// defaults write com.apple.WindowManager").isEmpty)
        // A nested folder is still in scope.
        #expect(
            Self.hits("_ = system (cmd)", path: "HCReach/Deep/Nested.swift") == [
                "HCReach/Deep/Nested.swift: system("
            ])
        // Outside the bring-forward scope the settings rule doesn't apply.
        #expect(Self.hits("let d = UserDefaults.standard", path: "HCAudio/X.swift").isEmpty)
    }

    @Test func eachSideDoorTokenIsCaught() {
        let planted: [(String, String)] = [
            ("LSOpenCFURLRef(u, nil)", "LSOpen"), ("LSSetDefaultHandlerForURLScheme(s, b)", "LSSet"),
            ("AESendMessage(e, nil, 0, 0)", "AESend"),
            ("let d = NSAppleEventDescriptor()", "NSAppleEventDescriptor"),
            ("let a = SBApplication(bundleIdentifier: b)", "SBApplication"),
            ("import ScriptingBridge", "ScriptingBridge"),
            ("execv(path, argv)", "execv"), ("let child = fork ()", "fork("), ("w.openURL(u)", "openURL"),
            ("let s = NSSelectorFromString(n)", "NSSelectorFromString"), ("o.perform(s)", "perform("),
            ("o.setValue(true, forKey: k)", "setValue("), ("let t = NSTask()", "NSTask"),
            ("posix_spawn(&pid, p, nil, nil, a, e)", "posix_spawn"),
            ("let s = NSAppleScript(source: x)", "NSAppleScript"),
            ("SMAppService.mainApp", "SMAppService"), ("dlsym(h, n)", "dlsym"),
            ("NSWorkspace.shared\n    .open(u)", "NSWorkspace.shared.open"), ("app.unhide()", "unhide("),
            ("AXUIElementSetAttributeValue(w, a, v)", "AXUIElementSetAttributeValue"),
            ("let r = kAXRaiseAction", "kAXRaiseAction"), ("NSApp.activate()", "NSApp"),
            ("let o: NSApplication.ActivationOptions = .activateAllWindows", "activateAllWindows"),
            ("app.terminate()", "terminate("), ("app.forceTerminate()", "forceTerminate"),
            ("CGSSetSpace(c, s)", "CGSSet"), ("SLSSetWindowLevel(c, w, l)", "SLSSet"),
        ]
        for (text, token) in planted {
            #expect(Self.hits(text).contains("HCReach/Planted.swift: \(token)"), "\(token)")
        }
        #expect(Self.hits("let p: NSApplication.ActivationPolicy = .regular").isEmpty)
        #expect(Self.hits("let f = app.isTerminated").isEmpty)
    }

    @Test func plantedActivationOutsideTheActivatorIsCaught() {
        #expect(
            Self.hits("_ = app.activate(\n    options: [])", path: "HCReach/BringForward.swift") == [
                "HCReach/BringForward.swift: activate(options:"
            ])
        #expect(
            Self.hits("_ = t.activate (from: s, options: [])", path: "HCClient/ClientApp.swift") == [
                "HCClient/ClientApp.swift: activate(from:"
            ])
        // A second call in the activator itself, or non-empty options, is caught too.
        let twice = "_ = t.activate(from: s, options: [])\n_ = t.activate(from: s, options: [])"
        #expect(
            Self.hits(twice, path: BringForwardScan.activatorPath).contains(
                "\(BringForwardScan.activatorPath): activate(from:"))
        #expect(
            Self.hits("_ = t.activate(options: [.activateAllWindows])", path: BringForwardScan.activatorPath)
                .contains("\(BringForwardScan.activatorPath): options: not []"))
        // A dispatch source's `.activate()` is not an app activation.
        #expect(Self.hits("source.activate()", path: "HCClient/ExitSignals.swift").isEmpty)
    }

    /// ADR 0024 amendment (human 2026-12-22): the Accessibility rung's APIs are allowed in its one file, once each,
    /// and nowhere else; only the activator may call it.
    @Test func theAXRaiseRungIsPinnedToItsOneFile() throws {
        let files = try SwiftSource.files(under: Self.allSources)
        let raise = try #require(files.first { $0.path == BringForwardScan.axRaisePath })
        #expect(BringForwardScan.sourceHits([raise]) == [])
        let set =
            "AXUIElementSet" + "AttributeValue(app, kAXFrontmost" + "Attribute as CFString, kCFBooleanTrue)"
        #expect(!Self.hits(set, path: "HCReach/BringForward.swift").isEmpty)
        #expect(!Self.hits(set + "\n" + set, path: BringForwardScan.axRaisePath).isEmpty)  // twice is a hit
        let press = "AXUIElementPerform" + "Action(w, kAXRaise" + "Action as CFString)"
        #expect(!Self.hits(press, path: "HCClient/BringForwardWiring.swift").isEmpty)
        let call = "_ = " + BringForwardScan.axRaise + ".raise(pid: 1)"
        #expect(
            Self.hits(call, path: "HCReach/BringForward.swift") == [
                "HCReach/BringForward.swift: \(BringForwardScan.axRaise)"
            ])
        #expect(Self.hits(call, path: BringForwardScan.activatorPath).isEmpty)
    }

    /// reach-any (ADR 0069): each window step's API lives in its one file, once; only the composite names the step
    /// types and only the client wiring builds the composite.
    @Test func theWindowStepsArePinnedToTheirFiles() throws {
        let files = try SwiftSource.files(under: Self.allSources)
        for pin in BringForwardScan.windowPins {
            let file = try #require(files.first { $0.path == pin.path }, "\(pin.path)")
            let code = SwiftSource.code(file.text, keepStrings: true)
            #expect(BringForwardScan.count(code, pin.token) == 1, "\(pin.path)")
            #expect(BringForwardScan.sourceHits([file]) == [], "\(pin.path)")
            let twice = "_ = a.\(pin.token)x)\n_ = b.\(pin.token)y)"
            #expect(!Self.hits(twice, path: pin.path).isEmpty, "\(pin.path) twice")
            #expect(!Self.hits("_ = a.\(pin.token)x)", path: "HCReach/BringForward.swift").isEmpty)
            for other in BringForwardScan.windowPins where other.path != pin.path {
                #expect(!Self.hits("_ = a.\(other.token)x)", path: pin.path).isEmpty, "\(other.token)")
            }
        }
        let repair = BringForwardScan.windowRepair
        #expect(Self.hits("let r = \(repair)(trustedURL: f)", path: BringForwardScan.wiringPath).isEmpty)
        #expect(
            Self.hits("let r = \(repair)(trustedURL: f)", path: "HCClient/ClientApp.swift") == [
                "HCClient/ClientApp.swift: \(repair)"
            ])
        for step in BringForwardScan.windowSteps {
            #expect(Self.hits("_ = \(step).x()", path: BringForwardScan.windowRepairPath).isEmpty)
            #expect(
                Self.hits("_ = \(step).x()", path: "HCReach/BringForward.swift") == [
                    "HCReach/BringForward.swift: \(step)"
                ])
        }
    }

    @Test func plantedSystemWideTimeoutIsCaught() {
        let both = "let s = AXUIElementCreateSystemWide()\nAXUIElementSetMessagingTimeout(s, 0.05)"
        #expect(
            Self.hits(both, path: BringForwardScan.frontmostPath) == [
                "\(BringForwardScan.frontmostPath): AXUIElementSetMessagingTimeout with AXUIElementCreateSystemWide"
            ])
        #expect(
            Self.hits("let s = AXUIElementCreateSystemWide ()", path: "HCAccess/Walker.swift") == [
                "HCAccess/Walker.swift: AXUIElementCreateSystemWide"
            ])
    }

    @Test func plantedEntryPointsOutsideTheirPinsAreCaught() {
        #expect(
            Self.hits("_ = backend.probe(pid: 1, from: 2, rung: .plain)", path: "HCClient/X.swift") == [
                "HCClient/X.swift: .probe(pid:"
            ])
        #expect(
            Self.hits("_ = backend.report()", path: "HCReach/BringForward.swift") == [
                "HCReach/BringForward.swift: .report()"
            ])
        #expect(
            Self.hits("let p = ActivationProbe(backend: b, clock: c, pause: p)", path: "HCClient/X.swift")
                == [
                    "HCClient/X.swift: ActivationProbe("
                ])
        #expect(
            Self.hits("let e = BringForward(workspace: w, ax: a)", path: "HCClient/ClientApp.swift") == [
                "HCClient/ClientApp.swift: BringForward("
            ])
        #expect(Self.hits("let e = BringForward(workspace: w)", path: BringForwardScan.wiringPath).isEmpty)
        let activator = BringForwardScan.activator
        let frontmost = BringForwardScan.frontmost
        #expect(
            Self.hits("let a = \(activator)()", path: "HCClient/X.swift") == [
                "HCClient/X.swift: \(activator)"
            ])
        #expect(Self.hits("let a = \(activator)()", path: BringForwardScan.toolMain).isEmpty)
        #expect(
            Self.hits("let f = \(frontmost)()", path: "HCReach/Other.swift") == [
                "HCReach/Other.swift: \(frontmost)"
            ])
    }

    @Test func noTestOrSupportFileNamesTheRealActivationBackends() throws {
        let files =
            try SwiftSource.files(under: ReachPaths.tests) + SwiftSource.files(under: ReachPaths.support)
        for file in files {
            #expect(!file.text.contains(BringForwardScan.activator), "\(file.path)")
            #expect(!file.text.contains(BringForwardScan.frontmost), "\(file.path)")
        }
    }
}
