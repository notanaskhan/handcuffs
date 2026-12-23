import Foundation
import Testing

/// F057 guardrails G-P1–G-P6 (docs/sprints/F057.md § 7, § 14.3): the one perform call and its only action, no
/// coordinate, key or mouse path in the press code, the gate right before the press, the real backend built only
/// in the wiring, nothing printed or logged from the read-back, and the wiring passing the real press seam.
/// Each scan is a pure function with a planted test. Banned tokens are spelled in pieces.
struct ActPressGuardrailTests {
    static let perform = "AXUIElement" + "PerformAction"
    static let realFile = "HCAccess/RealAXPressBackend.swift"
    /// ADR 0024 amendment (human 2026-12-22): bring-forward's one raise of the target's main window.
    static let raiseFile = "HCReach/RealAX" + "Raise.swift"
    static let raiseCall = perform + "(window,kAXRaise" + "Action"
    static let pressFiles: Set<String> = [
        "HCClient/ActPress.swift", "HCAccess/ReadBack.swift", "HCAccess/ReadBackReader.swift",
        "HCAccess/AXPress.swift", realFile,
        // pointer-click (ADR 0071): the click ladder and the seam (no input path, no output either)
        "HCClient/ClickLadder.swift", "HCClient/ActPressIO.swift",
    ]
    static let otherActions = [
        "kAXRaise", "kAXShowMenu", "kAXPick", "kAXConfirm", "kAXIncrement", "kAXDecrement", "kAXCancel",
    ].map { $0 + "Action" }
    static let noInputPath = [
        "CG" + "Event", "postTo" + "Pid", "ledger" + ".", "Event" + "Sink", "CopyElement" + "AtPosition",
        "kAXPosition" + "Attribute", "kAXSize" + "Attribute", "AXUIElement" + "SetAttributeValue",
        "CreateSystem" + "Wide",
    ]
    static let noOutput = [
        "pr" + "int(", "Log" + "ger", "os_" + "log", "ClientEvent" + "Log", "NS" + "Log", "du" + "mp(",
    ]

    static func violations(_ files: [SourceFile]) -> [String] {
        var found: [String] = []
        let performing = ActGuardrailTests.hits(perform, files, keepStrings: true).filter { $0 != raiseFile }
        if performing != [realFile] { found.append("G-P1 perform in \(performing.sorted())") }
        if let raise = files.first(where: { $0.path == raiseFile }) {
            let squeezed = SwiftSource.squeezed(raise.text, keepStrings: true)
            if squeezed.components(separatedBy: perform + "(").count != 2 || !squeezed.contains(raiseCall) {
                found.append("G-P1 the raise file makes one perform call, with kAXRaiseAction")
            }
        }
        if let real = files.first(where: { $0.path == realFile }) {
            let squeezed = SwiftSource.squeezed(real.text, keepStrings: true)
            if squeezed.components(separatedBy: perform + "(").count != 2
                || !squeezed.contains(perform + "(element,nameasCFString)")
                || !squeezed.contains("case.press:kAXPressAction" + "case.showMenu:kAXShowMenu" + "Action")
                || !squeezed.contains("case.pick:kAXPick" + "Action}")
            {
                found.append("G-P1 one perform call, its action from the closed switch")
            }
        }
        for token in otherActions {
            let at = ActGuardrailTests.hits(token, files, keepStrings: true)
            let onlyTheRaise = token == "kAXRaise" + "Action" && at == [raiseFile]
            // pointer-click ladder rung 4: AXShowMenu and AXPick, only in the real press backend's closed switch
            let ladder = ["kAXShow" + "MenuAction", "kAXPick" + "Action"].contains(token) && at == [realFile]
            if !at.isEmpty && !onlyTheRaise && !ladder { found.append("G-P1 \(token)") }
        }
        for file in files where pressFiles.contains(file.path) {
            let code = SwiftSource.code(file.text, keepStrings: true)
            for token in noInputPath where code.contains(token) {
                found.append("G-P2 \(token) in \(file.path)")
            }
            if file.path != realFile {
                for token in noOutput where code.contains(token) {
                    found.append("G-P5 \(token) in \(file.path)")
                }
                if code.contains("CustomStringConvertible") || code.contains("CustomDebugStringConvertible") {
                    found.append("G-P5 description in \(file.path)")
                }
            }
        }
        found += gateViolations(files)
        let builds = ActGuardrailTests.hits("RealAXPress" + "Backend(", files)
        if !builds.isSubset(of: ["HCClient/ActWiring.swift", "HCClient/CuWiring.swift"]) {  // CU: reads only
            found.append("G-P4 built in \(builds.sorted())")
        }
        if let wiring = files.first(where: { $0.path == "HCClient/ActWiring.swift" }),
            !SwiftSource.squeezed(wiring.text).contains("press:ActPressIO(backend:")
        {
            found.append("G-P6 the wiring doesn't pass the press seam")
        }
        return found
    }

    /// G-P3: in ActPress.swift the press call comes once, right after the effect gate (nothing in between), and
    /// the press timeout is set before the Live re-read; `.press(` on the seam appears in no other HCClient file.
    static func gateViolations(_ files: [SourceFile]) -> [String] {
        let client = files.filter { $0.path.hasPrefix("HCClient/") && $0.path != "HCClient/ActPress.swift" }
        var found: [String] = []
        if !ActGuardrailTests.hits("io.press(", client).isEmpty {
            found.append("G-P3 press outside ActPress")
        }
        guard let press = files.first(where: { $0.path == "HCClient/ActPress.swift" }) else { return found }
        let code = SwiftSource.squeezed(press.text)
        let gate = "iflet" + "refusal=executor.gate(passed){return.refused(refusal)}"
        if code.components(separatedBy: "io.press(").count != 2
            || !code.contains(gate + "letcode=io.press(node,action)")
        {
            found.append("G-P3 the press doesn't follow the gate")
        }
        let timeout = code.range(of: "io.setTimeout(node,Self.pressTimeoutS)")
        // F185: the re-read is `held(for: passed)` (latch, Live, then the task fence).
        let held = code.range(of: "iflet" + "refusal=checks.held(for:passed){return.refused(refusal)}")
        let ordered = timeout.flatMap { set in held.map { set.lowerBound < $0.lowerBound } } ?? false
        if !ordered { found.append("G-P3 the press timeout isn't set before the Live re-read") }
        return found
    }

    @Test func thePressPathHoldsItsGuardrails() throws {
        #expect(Self.violations(try SwiftSource.files(under: ActGuardrailTests.sources)) == [])
    }

    @Test func plantedPressBypassesAreCaught() throws {
        let real = try SwiftSource.files(under: ActGuardrailTests.sources)
        func with(_ path: String, _ text: String) -> [SourceFile] {
            real.filter { $0.path != path } + [SourceFile(path: path, text: text)]
        }
        let sneaky: [[SourceFile]] = [
            with("HCClient/Sneaky.swift", "let e = \(Self.perform)(x, kAXPressAction as CFString)\n"),
            with("HCClient/Sneaky.swift", "let a = k" + "AXRaiseAction\n"),
            with("HCClient/Sneaky.swift", "let r = RealAXPress" + "Backend()\n"),
            with("HCAccess/ReadBack.swift", "func f() { pr" + "int(shot) }\n"),
            with("HCClient/ActPress.swift", "let s = ledger" + ".down(x)\n"),
            with("HCClient/Sneaky.swift", "let c = io.press(target)\n"),
            with("HCClient/ActWiring.swift", "let w = 1\n"),
        ]
        for (at, tree) in sneaky.enumerated() { #expect(!Self.violations(tree).isEmpty, "planted \(at)") }
        let press = try #require(real.first { $0.path == "HCClient/ActPress.swift" })
        let late = press.text.replacingOccurrences(
            of: "let code = io.press(node, action)",
            with: "world.sleepMs(1)\n        let code = io.press(node, action)")
        #expect(!Self.gateViolations(with("HCClient/ActPress.swift", late)).isEmpty)
    }
}
