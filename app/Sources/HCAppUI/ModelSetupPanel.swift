import AppKit
import HCAppCore

/// F154 (docs/sprints/F154.md § 0.11): the model setup window. No logic: everything shown comes from
/// `ModelSetupViewModel`, every control forwards to `ModelSetupActions`. The key field is an
/// `NSSecureTextField` (never echoed, no copy); its text goes straight into a `SecretText` and is cleared when
/// the model says the key was saved.
public struct ModelSetupActions {
    public var chooseProvider: (Int) -> Void = { _ in }
    public var chooseModel: (Int) -> Void = { _ in }
    public var editModel: (String) -> Void = { _ in }
    public var editAddress: (String) -> Void = { _ in }
    public var editKey: (SecretText) -> Void = { _ in }
    public var save: () -> Void = {}
    public var deleteKey: () -> Void = {}
    public var tryAgain: () -> Void = {}
    public var replace: () -> Void = {}
    public var cancelReplace: () -> Void = {}

    public init() {}
}

@MainActor
public final class ModelSetupPanel: NSObject, NSTextFieldDelegate {
    public let window: NSPanel
    let actions: ModelSetupActions
    let provider = NSPopUpButton()
    let modelMenu = NSPopUpButton()
    let modelField = NSTextField()
    let address = NSTextField()
    public let keyField = NSSecureTextField()
    let labels = (0..<9).map { _ in NSTextField(wrappingLabelWithString: "") }
    let saveButton = NSButton()
    let deleteButton = NSButton()
    let tryAgainButton = NSButton()
    let replaceButton = NSButton()
    let cancelButton = NSButton()

    public init(actions: ModelSetupActions) {
        self.actions = actions
        window = NSPanel(
            contentRect: NSRect(x: 0, y: 0, width: 520, height: 560),
            styleMask: [.titled, .closable, .nonactivatingPanel],
            backing: .buffered, defer: true)
        super.init()
        window.isReleasedWhenClosed = false
        window.isFloatingPanel = true
        window.hidesOnDeactivate = false
        window.becomesKeyOnlyIfNeeded = false
        window.title = AppText.setupTitle
        for (button, title, selector) in [
            (saveButton, AppText.save, #selector(saveClicked)),
            (deleteButton, AppText.deleteKey, #selector(deleteClicked)),
            (tryAgainButton, AppText.tryAgain, #selector(tryAgainClicked)),
            (replaceButton, AppText.replace, #selector(replaceClicked)),
            (cancelButton, AppText.close, #selector(cancelClicked)),
        ] {
            button.title = title
            button.bezelStyle = .rounded
            button.target = self
            button.action = selector
        }
        provider.target = self
        provider.action = #selector(providerChosen)
        modelMenu.target = self
        modelMenu.action = #selector(modelChosen)
        for field in [modelField, address, keyField] as [NSTextField] { field.delegate = self }
        keyField.placeholderString = AppText.keyLabel
        address.placeholderString = AppText.addressLabel
        let stack = NSStackView(views: [
            provider, labels[0], modelMenu, modelField, address, labels[1], keyField, labels[2],
            NSStackView(views: [deleteButton, tryAgainButton]), labels[3], labels[4], labels[5], labels[6],
            labels[7], labels[8], NSStackView(views: [replaceButton, cancelButton]), saveButton,
        ])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.edgeInsets = NSEdgeInsets(top: 16, left: 16, bottom: 16, right: 16)
        window.contentView = stack
    }

    public func render(_ view: ModelSetupViewModel) {
        provider.removeAllItems()
        provider.addItems(withTitles: view.providerTitles)
        provider.selectItem(at: view.selectedProvider)
        modelMenu.removeAllItems()
        modelMenu.addItems(withTitles: view.modelChoices)
        if let index = view.selectedModel { modelMenu.selectItem(at: index) }
        modelMenu.isHidden = view.modelIsTyped
        modelField.isHidden = !view.modelIsTyped
        if modelField.currentEditor() == nil { modelField.stringValue = view.modelField }
        if address.currentEditor() == nil { address.stringValue = view.address }
        keyField.isHidden = !view.keyFieldVisible
        if view.keyCleared { keyField.stringValue = "" }
        let lines = [
            view.accessLine, view.hostLabel ?? "", view.keyLine ?? "", view.decisionsLine, view.speechLine,
            view.metricsLine, view.reason ?? "", view.notice ?? "",
            view.confirmVisible ? view.confirmLine : "",
        ]
        for (label, text) in zip(labels, lines) {
            label.stringValue = text
            label.isHidden = text.isEmpty
        }
        deleteButton.isHidden = !view.keyFieldVisible
        deleteButton.isEnabled = view.deleteEnabled
        tryAgainButton.isHidden = !view.tryAgainVisible
        replaceButton.isHidden = !view.confirmVisible
        cancelButton.isHidden = !view.confirmVisible
        saveButton.isEnabled = view.saveEnabled
    }

    public func controlTextDidChange(_ note: Notification) {
        guard let field = note.object as? NSTextField else { return }
        if field === keyField {
            actions.editKey(SecretText(keyField.stringValue))
        } else if field === modelField {
            actions.editModel(modelField.stringValue)
        } else if field === address {
            actions.editAddress(address.stringValue)
        }
    }

    @objc func providerChosen() { actions.chooseProvider(provider.indexOfSelectedItem) }
    @objc func modelChosen() { actions.chooseModel(modelMenu.indexOfSelectedItem) }
    @objc func saveClicked() { actions.save() }
    @objc func deleteClicked() { actions.deleteKey() }
    @objc func tryAgainClicked() { actions.tryAgain() }
    @objc func replaceClicked() { actions.replace() }
    @objc func cancelClicked() { actions.cancelReplace() }
}
