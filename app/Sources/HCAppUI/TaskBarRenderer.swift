import AppKit
import HCAppCore

/// F180: the bar's controls call these closures; the app wires them to `TaskBarDriver`.
@MainActor
public final class TaskBarActions: NSObject, NSTextFieldDelegate {
    let handle: (TaskBarViewModel.Action) -> Void
    let edited: (String) -> Void
    let escape: () -> Void

    public init(
        handle: @escaping (TaskBarViewModel.Action) -> Void, edited: @escaping (String) -> Void,
        escape: @escaping () -> Void
    ) {
        self.handle = handle
        self.edited = edited
        self.escape = escape
    }

    @objc public func submitButton(_ sender: Any?) { handle(.submit) }
    @objc public func stopButton(_ sender: Any?) { handle(.stop) }
    @objc public func targetChosen(_ sender: NSPopUpButton) {
        if let item = sender.selectedItem, item.tag >= 0 { handle(.chooseTarget(item.tag)) }
    }
    @objc public func historyChosen(_ sender: NSPopUpButton) {
        if let item = sender.selectedItem, item.tag >= 0 { handle(.chooseHistory(item.tag)) }
    }

    public func controlTextDidChange(_ notification: Notification) {
        if let field = notification.object as? NSTextField { edited(field.stringValue) }
    }

    /// Return submits; Esc closes the bar (and sends nothing). Everything else is the field's own.
    public func control(_ control: NSControl, textView: NSTextView, doCommandBy selector: Selector) -> Bool {
        if selector == #selector(NSResponder.insertNewline(_:)) {
            handle(.submit)
            return true
        }
        if selector == #selector(NSResponder.cancelOperation(_:)) {
            escape()
            return true
        }
        return false
    }
}

/// F180 (contract § 3.2, G-T2): `TaskBarViewModel` → the panel's views. No logic. Every string is set through
/// `stringValue` or `title` (plain text): no attributed strings, no markdown, no link detection, no text views.
/// Labels are neither editable nor selectable; the input field takes no rich text or images.
@MainActor
public final class TaskBarRenderer {
    public let panel: TaskBarPanel
    let actions: TaskBarActions
    public let field = NSTextField()
    public let submitButton = NSButton()
    public let stopButton = NSButton()
    public let targetPopUp = NSPopUpButton(frame: .zero, pullsDown: false)
    public let historyPopUp = NSPopUpButton(frame: .zero, pullsDown: true)
    public let modeLabel = TaskBarRenderer.label()
    public let targetLabel = TaskBarRenderer.label()
    public let reasonLabel = TaskBarRenderer.label()
    public let noticeLabel = TaskBarRenderer.label()
    public let voiceLabel = TaskBarRenderer.label()  // F102: "Listening…" and the partial, plain text
    public let linesStack = NSStackView()

    public init(panel: TaskBarPanel, actions: TaskBarActions) {
        self.panel = panel
        self.actions = actions
        field.isEditable = true
        field.allowsEditingTextAttributes = false
        field.importsGraphics = false
        field.isAutomaticTextCompletionEnabled = false
        field.usesSingleLineMode = true
        field.delegate = actions
        submitButton.bezelStyle = .push
        submitButton.target = actions
        submitButton.action = #selector(TaskBarActions.submitButton(_:))
        submitButton.keyEquivalent = "\r"
        stopButton.bezelStyle = .push
        stopButton.target = actions
        stopButton.action = #selector(TaskBarActions.stopButton(_:))
        targetPopUp.target = actions
        targetPopUp.action = #selector(TaskBarActions.targetChosen(_:))
        historyPopUp.target = actions
        historyPopUp.action = #selector(TaskBarActions.historyChosen(_:))
        linesStack.orientation = .vertical
        linesStack.alignment = .leading
        let buttons = NSStackView(views: [submitButton, stopButton, historyPopUp])
        let stack = NSStackView(views: [
            modeLabel, targetLabel, targetPopUp, voiceLabel, field, buttons, reasonLabel, noticeLabel,
            linesStack,
        ])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.edgeInsets = NSEdgeInsets(top: 28, left: 16, bottom: 16, right: 16)
        panel.contentView = stack
        panel.onEscape = actions.escape
    }

    static func label() -> NSTextField {
        let label = NSTextField(labelWithString: "")
        label.isSelectable = false
        label.allowsEditingTextAttributes = false
        return label
    }

    /// Items built one by one, each tagged with its model index (addItems(withTitles:) drops duplicate titles,
    /// which would shift indexes). A pull-down's title item has tag -1.
    static func fill(_ popUp: NSPopUpButton, _ titles: [String], title: String? = nil) {
        popUp.removeAllItems()
        let menu = popUp.menu ?? NSMenu()
        if let title { menu.addItem(Self.item(title, tag: -1)) }
        for (index, text) in titles.enumerated() { menu.addItem(Self.item(text, tag: index)) }
        popUp.menu = menu
    }

    static func item(_ title: String, tag: Int) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        item.tag = tag
        return item
    }

    public func render(_ model: TaskBarViewModel) {
        modeLabel.stringValue = model.modeLine
        targetLabel.stringValue = model.targetLine
        field.placeholderString = model.placeholder
        if field.stringValue != model.field { field.stringValue = model.field }
        Self.fill(targetPopUp, model.targetChoices)
        if let selected = model.selectedTarget { targetPopUp.selectItem(withTag: selected) }
        Self.fill(historyPopUp, model.history, title: AppText.recentTasks)
        historyPopUp.isEnabled = !model.history.isEmpty
        submitButton.title = model.submitTitle
        submitButton.isEnabled = model.submitEnabled
        stopButton.title = model.stopTitle
        stopButton.isEnabled = true
        reasonLabel.stringValue = model.reason ?? ""
        noticeLabel.stringValue = model.notice ?? ""
        voiceLabel.stringValue = model.voiceLine ?? ""
        for view in linesStack.arrangedSubviews { view.removeFromSuperview() }
        for line in model.lines {
            let label = Self.label()
            label.stringValue = line
            linesStack.addArrangedSubview(label)
        }
    }
}
