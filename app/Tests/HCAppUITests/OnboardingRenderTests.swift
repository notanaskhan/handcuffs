import AppKit
import SwiftUI
import Testing

@testable import HCAppCore
@testable import HCAppUI

private final class Probe: PermissionProbe {
    var states: [Permission: PermissionState] = [:]
    func state(_ permission: Permission) -> PermissionState { states[permission] ?? .missing }
}

private final class Settings: SettingsStore {
    var values: [String: String] = [:]
    func string(forKey key: String) -> String? { values[key] }
    func set(_ value: String, forKey key: String) { values[key] = value }
}

/// Onboarding, drawn off-screen for every step (no window is shown). With `HC_RENDER_DIR` set, each step is
/// also written there as onboarding-<name>-light.png and -dark.png for the human to look at.
@MainActor
@Suite struct OnboardingRenderTests {
    static func boards() -> [(String, OnboardingBoard)] {
        let probe = Probe()
        let model = OnboardingModel(probe: probe, store: Settings(), launch: .app)
        var out: [(String, OnboardingBoard)] = []
        out.append(("welcome", OnboardingBoard(model)))
        _ = model.next()
        out.append(("intro", OnboardingBoard(model)))
        _ = model.next()
        probe.states = [.accessibility: .granted, .microphone: .undetermined]
        _ = model.permissionClicked(.screenRecording)
        model.refresh()
        out.append(("permissions", OnboardingBoard(model)))
        let help = OnboardingModel(probe: probe, store: Settings(), launch: .terminal)
        _ = help.next()
        _ = help.next()
        _ = help.permissionClicked(.inputMonitoring)
        help.toggleHelp(.inputMonitoring)
        out.append(("permissions-help", OnboardingBoard(help)))
        _ = model.skip()
        model.speech = .offer(name: "English (United States)")
        out.append(("speech", OnboardingBoard(model)))
        _ = model.skip()
        var snapshot = SessionHost.Snapshot(
            phase: .ready, mode: .live, agentName: "cli", unexpectedLive: false)
        snapshot.routing = .saved(provider: "Anthropic", model: "claude-sonnet-5-6", customHost: nil)
        model.snapshot = snapshot
        out.append(("model", OnboardingBoard(model)))
        _ = model.next()
        out.append(("practice", OnboardingBoard(model)))
        _ = model.tryPractice()
        model.sent(id: "tsk_render")
        out.append(("practice-running", OnboardingBoard(model)))
        model.task(
            .brain(
                .result(
                    .init(
                        task: "tsk_render", agent: "agt_cli", outcome: .done, reason: nil, planned: 3,
                        denied: 0))))
        _ = model.next()
        out.append(("done", OnboardingBoard(model)))
        return out
    }

    @Test func everyStepRendersAtTheWindowWidth() throws {
        let boards = Self.boards()
        #expect(
            boards.map(\.1.step) == [
                .welcome, .intro, .permissions, .permissions, .speech, .model, .practice, .practice, .done,
            ])
        for (name, board) in boards {
            let image = try #require(
                GraphiteRenderTests.image(OnboardingView(board: board, actions: .init()), dark: false),
                "\(name)")
            #expect(image.width >= Int(OnboardingView.size.width), "\(name)")
        }
    }

    @Test func thePanelNeverActivatesTheApp() {
        let panel = OnboardingPanel()
        #expect(panel.window.styleMask.contains(.nonactivatingPanel))
        #expect(panel.window.styleMask.contains(.closable))
        #expect(!panel.window.isVisible)
    }

    @Test func writeStepsWhenAsked() throws {
        guard let dir = ProcessInfo.processInfo.environment["HC_RENDER_DIR"] else { return }
        for (name, board) in Self.boards() {
            for dark in [false, true] {
                let framed = OnboardingView(board: board, actions: .init())
                    .clipShape(RoundedRectangle(cornerRadius: Graphite.panelRadius, style: .continuous))
                    .overlay(
                        RoundedRectangle(cornerRadius: Graphite.panelRadius, style: .continuous)
                            .strokeBorder(Color.gHairline, lineWidth: 1)
                    )
                    .background(
                        RoundedRectangle(cornerRadius: Graphite.panelRadius, style: .continuous)
                            .fill(Color.gSurface).shadow(color: .gShadow, radius: 9, y: 8)
                    )
                    .padding(28)
                    .background(Color.gRaised)
                let image = try #require(GraphiteRenderTests.image(framed, dark: dark))
                try GraphiteRenderTests.write(
                    image, to: "\(dir)/onboarding-\(name)-\(dark ? "dark" : "light").png")
            }
        }
    }
}
