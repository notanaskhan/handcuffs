import Foundation
import Testing

/// F153 guardrails (contract § 5, Rev 2 R4/R11, R14 d): source scans with planted meta tests.
/// - G-C1: a reply is built only in ConfirmCardModel; `.answer(` on the model only in ConfirmDriver; ADR 0083:
///   `.spoken(` on the model only in ConfirmDriver, on the driver only in ConfirmWiring; the
///   driver's `clicked(` only from the renderer wiring and the batch B tool; no voice, push-to-talk or task-bar
///   file names the pop-up's model, driver or reply.
/// - G-C8: no logging in the pop-up's files; the batch B tool prints fixed fact lines only (no card field).
/// - G-T5 (extended): nothing in the pop-up makes a window key; `orderFrontRegardless` only in the renderer's
///   `present`; the panel's mask is the one literal in its initialiser.
/// - T5g: the buttons are views: no NSButton, target-action or performClick in the pop-up's files.
/// - The batch B tool is never bundled into the app.
@Suite struct ConfirmGuardrailTests {
    static let targets = ["HCAppCore", "HCAppUI", "HCMenuBar"]
    static let popUp: Set<String> = [
        "HCAppCore/AppChannelConfirm.swift", "HCAppCore/CardText.swift", "HCAppCore/ConfirmCardModel.swift",
        "HCAppCore/ConfirmClick.swift", "HCAppCore/ConfirmDriver.swift", "HCAppCore/ConfirmText.swift",
        "HCAppCore/SessionHostConfirm.swift", "HCAppUI/ConfirmPanel.swift", "HCAppUI/ConfirmButton.swift",
        "HCAppUI/ConfirmRenderer.swift", "HCMenuBar/ConfirmWiring.swift",
    ]

    static func files() throws -> [AppSources.File] { try AppSources.files(in: targets) }

    static func popUpFiles() throws -> [AppSources.File] {
        let found = try files().filter { popUp.contains($0.path) }
        #expect(found.count == popUp.count)
        return found
    }

    static func tool() throws -> AppSources.File {
        try #require(try AppSources.files(in: ["hc-card-check"]).first)
    }

    // --- G-C1 ---------------------------------------------------------------------------------------------

    static func replyHits(_ files: [AppSources.File]) -> [String] {
        var hits: [String] = []
        for file in files {
            if file.code.contains(".confirmReply(card:") && file.path != "HCAppCore/ConfirmCardModel.swift" {
                hits.append("\(file.path) builds a reply")
            }
            if file.code.contains(".confirmView(card:") && file.path != "HCAppCore/ConfirmCardModel.swift" {
                hits.append("\(file.path) builds a view")
            }
            if file.code.contains("model.answer(") && file.path != "HCAppCore/ConfirmDriver.swift" {
                hits.append("\(file.path) answers the card")
            }
            if file.code.contains(".clicked(") && file.path != "HCMenuBar/ConfirmWiring.swift" {
                hits.append("\(file.path) clicks the card")
            }
            // ADR 0083 (security pass MEDIUM): a spoken answer reaches the card model only through the driver
            // (`.spoken(` on any receiver: only the driver and the pop-up's wiring), and the wiring's
            // `answerSpoken(` only from the app delegate's voice join
            let spokenAllowed: Set<String> = [
                "HCAppCore/ConfirmDriver.swift", "HCMenuBar/ConfirmWiring.swift",
            ]
            if file.code.contains(".spoken(") && !spokenAllowed.contains(file.path) {
                hits.append("\(file.path) answers the card by voice")
            }
            let answerAllowed: Set<String> = ["HCMenuBar/ConfirmWiring.swift", "HCMenuBar/AppDelegate.swift"]
            if file.code.contains("answerSpoken(") && !answerAllowed.contains(file.path) {
                hits.append("\(file.path) answers the card by voice")
            }
            let voiceOrBar = ["PTT", "Voice", "TaskBar", "Hotkey", "PushToTalk", "Mic"].contains {
                file.path.contains($0)
            }
            if voiceOrBar {
                for name in ["ConfirmCardModel", "ConfirmDriver", "confirmReply", "ReplyAnswer", ".clicked("]
                where file.code.contains(name) {
                    hits.append("\(file.path) names \(name)")
                }
            }
        }
        return hits
    }

    @Test func gC1RepliesComeOnlyFromThePopUp() throws {
        #expect(Self.replyHits(try Self.files()) == [])
        let planted = AppSources.File(
            path: "HCMenuBar/PTTWiring.swift", code: "driver.model.answer(.yes, epoch: 1)")
        #expect(Self.replyHits([planted]) == ["HCMenuBar/PTTWiring.swift answers the card"])  // R14 d
        let built = AppSources.File(
            path: "HCAppCore/TaskBarModel.swift",
            code: "send(.confirmReply(card: c, actionID: a, decisionID: d, answer: .yes))")
        #expect(!Self.replyHits([built]).isEmpty)
        for (path, code) in [
            ("HCAppCore/PTTCard.swift", "driver.model.spoken(card: c, true)"),
            ("HCAppCore/PTTModel.swift", "x.spoken(card: c, true)"),
            ("HCMenuBar/PTTWiring.swift", "confirm?.answerSpoken(card: c, true)"),
        ] {
            let planted = AppSources.File(path: path, code: code)
            #expect(Self.replyHits([planted]).contains("\(path) answers the card by voice"), "\(path)")
        }
    }

    // --- G-C8 ---------------------------------------------------------------------------------------------

    static let logging = [
        "print(", "NSLog", "os_log", "Logger(", ".log(", "FileHandle.standardError", "debugPrint(",
    ]

    @Test func gC8NoLoggingInThePopUp() throws {
        for file in try Self.popUpFiles() {
            for name in Self.logging { #expect(!file.code.contains(name), "\(file.path) names \(name)") }
        }
        let tool = try Self.tool()
        let prints = tool.code.split(separator: "\n").filter { $0.contains("print(") }
        #expect(prints.count == 3)
        for line in prints {
            for field in ["show.", ".text", ".target", "Name", ".action", "why"] {
                #expect(!line.contains(field), "hc-card-check prints \(field)")
            }
        }
    }

    // --- G-T5 (extended), T5g ------------------------------------------------------------------------------

    static let keyForms = ["makeKey", "becomeKey(", "makeMain", ".activate(", "activateIgnoringOtherApps"]

    @Test func gT5NothingMakesThePopUpKey() throws {
        for file in try Self.popUpFiles() + [try Self.tool()] {
            for form in Self.keyForms { #expect(!file.code.contains(form), "\(file.path) names \(form)") }
            if file.code.contains("orderFrontRegardless") {
                #expect(file.path == "HCAppUI/ConfirmRenderer.swift", "\(file.path) shows a window")
            }
        }
        let panel = try #require(try Self.popUpFiles().first { $0.path == "HCAppUI/ConfirmPanel.swift" })
        #expect(panel.code.contains("[.nonactivatingPanel, .borderless]"))
        #expect(panel.code.contains("override public var canBecomeKey: Bool { false }"))
    }

    @Test func t5gTheButtonsHaveNoTargetAction() throws {
        for file in try Self.popUpFiles() where file.path.hasPrefix("HCAppUI/") {
            for form in ["NSButton", ".target =", ".action =", "performClick", "keyEquivalent"] {
                #expect(!file.code.contains(form), "\(file.path) names \(form)")
            }
        }
    }

    @Test func theToolIsNeverBundled() throws {
        let script = try String(
            contentsOf: AppSources.root.appendingPathComponent("../Support/make-menubar-app.sh")
                .standardizedFileURL,
            encoding: .utf8)
        #expect(!script.contains("hc-card-check") && script.contains("--product HCMenuBar"))
        #expect(script.contains("find \"$app\" -name 'hc-*'"))  // the bundle scan (security review LOW)
    }
}
