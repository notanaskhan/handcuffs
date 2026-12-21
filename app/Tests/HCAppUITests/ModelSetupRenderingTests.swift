import AppKit
import Dispatch
import Foundation
import HCAppCore
import Testing

@testable import HCAppUI

/// F154 (docs/sprints/F154.md § 0.6, S1, step 4): the setup panel, off-screen. The key field is a secure field
/// whose text goes straight into a `SecretText`; nothing shown holds a number; the menu routes the two new
/// items to their closures.
@MainActor
@Suite struct ModelSetupRenderingTests {
    /// A keychain with nothing in it (the UI tests never touch the real one, G-K5).
    final class EmptyKeychain: KeychainBackend {
        func accounts(service: String) -> Result<[String], KeychainFailure> {
            .failure(KeychainFailure(status: KeychainCode.itemNotFound))
        }
        func data(service: String, account: String) -> Result<[UInt8], KeychainFailure> {
            .failure(KeychainFailure(status: KeychainCode.itemNotFound))
        }
        func add(service: String, account: String, data: [UInt8]) -> Int32 { 0 }
        func delete(service: String) -> Int32 { KeychainCode.itemNotFound }
    }

    final class Host: SetupHostControl {
        var setupSnapshot = SessionHost.Snapshot.initial
        func reload() {}
    }

    final class Settings: SettingsStore {
        func string(forKey key: String) -> String? { nil }
        func set(_ value: String, forKey key: String) {}
    }

    static func model() -> ModelSetupModel {
        let worker = SetupWorker(
            work: DispatchQueue(label: "test.ui.work"), deliver: DispatchQueue(label: "test.ui"))
        return ModelSetupModel(
            keyStore: KeyStore(backend: EmptyKeychain(), account: "tester"),
            writer: RoutingWriter(
                location: RoutingLocation(base: NSTemporaryDirectory() + "hc-f154-ui-none")),
            store: SetupStore(settings: Settings()), host: Host(), worker: worker)
    }

    @Test func theKeyFieldIsSecureAndFeedsASecretText() {
        var typed: [SecretText] = []
        var actions = ModelSetupActions()
        actions.editKey = { typed.append($0) }
        let panel = ModelSetupPanel(actions: actions)
        #expect(type(of: panel.keyField) == NSSecureTextField.self)
        panel.keyField.stringValue = "hcF154uiCanary0000"
        panel.controlTextDidChange(
            Notification(name: NSControl.textDidChangeNotification, object: panel.keyField))
        #expect(typed.count == 1 && "\(typed[0])" == "<redacted>")
    }

    @Test func thePanelShowsNotMeasuredAndNoNumber() {
        let panel = ModelSetupPanel(actions: ModelSetupActions())
        let view = ModelSetupViewModel(Self.model())
        panel.render(view)
        let shown = panel.labels.filter { !$0.isHidden }.map(\.stringValue)
        #expect(shown.contains(AppText.notMeasured))
        #expect(shown.contains(AppText.decisionsLine) && shown.contains(AppText.speechLine))
        for text in shown { #expect(!text.contains { $0.isNumber }, "\(text)") }
        #expect(panel.keyField.stringValue.isEmpty)
        #expect(panel.tryAgainButton.isHidden && panel.replaceButton.isHidden)
    }

    @Test func theMenuRoutesSetupAndTryAgain() throws {
        var opened = 0
        var retried = 0
        let actions = MenuActions(stop: {}, retry: {}, quit: {})
        actions.openSetup = { opened += 1 }
        actions.tryKeychain = { retried += 1 }
        var snapshot = SessionHost.Snapshot(
            phase: .ready, mode: .rehearsal, agentName: nil, unexpectedLive: false)
        snapshot.keyIssue = .denied
        let menu = NSMenu()
        MenuRenderer.render(MenuModel(snapshot, build: "x"), into: menu, actions: actions)
        for title in [AppText.modelSetup, AppText.tryKeychainAgain] {
            let item = try #require(menu.items.first { $0.title == title })
            #expect(item.isEnabled)
            #expect(NSApplication.shared.sendAction(try #require(item.action), to: item.target, from: item))
        }
        #expect(opened == 1 && retried == 1)
        #expect(menu.items.contains { $0.title == AppText.keychainDenied })
    }
}
