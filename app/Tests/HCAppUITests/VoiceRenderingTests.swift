import AppKit
import Testing

@testable import HCAppCore
@testable import HCAppUI

/// F102 test step 2 (contract § 0.4, Rev 2 R18): the mic indicator in the status item (an enum, never a string:
/// G-A3) and in the bar (a fixed line plus the sanitised partial, as plain text).
@MainActor
@Suite struct VoiceRenderingTests {
    @Test func theStatusItemShowsTheMicWhileItMayBeOpen() {
        for state in [MicIndicator.State.opening, .listening, .finishing] {
            let look = StatusButtonRenderer.look(mode: .rehearsal, phase: .ready, mic: state)
            #expect(look.symbol == StatusButtonRenderer.micSymbol, "\(state)")
            #expect(look.accessibilityLabel == AppText.listeningLabel)
        }
        let off = StatusButtonRenderer.look(mode: .rehearsal, phase: .ready, mic: .off)
        #expect(off == StatusButtonRenderer.look(mode: .rehearsal, phase: .ready))
        #expect(off.symbol == StatusButtonRenderer.rehearsalSymbol)
    }

    @Test func theBarShowsTheVoiceLineAsPlainSanitisedText() {
        let app = TaskApp(pid: 9, bundleID: "com.apple.Notes", name: "Notes", isRegular: true)
        let model = TaskBarModel(workspace: UIWorkspace(app), ids: UIIDs(), selfIDs: [])
        model.voice = .listening
        model.heard = "click \u{202E}[x](https://evil.example)\n" + String(repeating: "a", count: 400)
        let view = TaskBarViewModel(model)
        let line = try? #require(view.voiceLine)
        #expect(line?.hasPrefix(AppText.listening + " click [x](https://evil.example) a") == true)
        #expect((line?.unicodeScalars.count ?? 0) <= AppText.listening.unicodeScalars.count + 1 + 201)
        #expect(line?.unicodeScalars.contains { AppText.isHidden($0) || $0 == "\n" } == false)
        let renderer = TaskBarRenderingTests.renderer()
        renderer.render(view)
        #expect(renderer.voiceLabel.stringValue == line)
        #expect(!renderer.voiceLabel.isEditable && !renderer.voiceLabel.isSelectable)
        model.voice = .off
        model.heard = nil
        renderer.render(TaskBarViewModel(model))
        #expect(renderer.voiceLabel.stringValue.isEmpty)
    }
}
