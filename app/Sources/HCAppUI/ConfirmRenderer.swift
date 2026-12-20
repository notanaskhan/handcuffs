import AppKit
import HCAppCore

/// F153 (contract § 1.4, Rev 2 R4/R5/R10; ADR 0053): `ConfirmCardModel.Card` → the panel's views. Fixed frames,
/// top to bottom (a flipped content view):
/// 1. the header (fixed wording, the tier);
/// 2. the trusted lines, built from trusted fields only: Action, Why (one per reason, then "+N more"),
///    Launches, Agent id, App bundle id, the text's line and character counts;
/// 3. a bordered, tinted box under a trusted title, holding the untrusted fields (agent name, app name, target)
///    each in its own clipping container, and the text in a clipped scroll view, never truncated;
/// 4. the buttons (must: Yes / No; heads-up: Now / Cancel) and the status line (time left, cards waiting).
/// No untrusted string is ever placed in the header or the trusted lines. Plain text only (`stringValue`).
@MainActor
public final class ConfirmRenderer: ConfirmShell {
    public let panel: ConfirmPanel
    public let content = FlippedView(frame: NSRect(origin: .zero, size: ConfirmPanel.size))
    public let header = ConfirmRenderer.label(bold: true)
    public private(set) var trusted: [NSTextField] = []
    public let boxTitle = ConfirmRenderer.label()
    public let box = FlippedView()
    public private(set) var untrusted: [NSView] = []
    public let textScroll = NSScrollView()
    public let textLabel = ConfirmRenderer.label(mono: true)
    public private(set) var buttons: [ConfirmButton] = []
    public let status = ConfirmRenderer.label()
    /// Accepted clicks and the panel's visibility go to the driver.
    public var onClick: (ConfirmCardModel.Button, Int) -> Void = { _, _ in }
    public var onVisible: (Bool) -> Void = { _ in }
    public var observed: (ClickGate.Press?, ClickGate.Press, Bool) -> Void = { _, _, _ in }
    /// The screens and the pointer, read when a card is placed (R5); tests pass fakes.
    public var screens: @MainActor () -> (pointer: CGPoint, screens: [CardPlacement.Screen], main: Int?) =
        ConfirmRenderer
        .liveScreens
    private var armed: Int?
    private var observer: NSObjectProtocol?

    public init(panel: ConfirmPanel = ConfirmPanel()) {
        self.panel = panel
        panel.contentView = content
        content.wantsLayer = true
        box.wantsLayer = true
        box.layer?.borderWidth = 1
        box.layer?.cornerRadius = 6
        box.layer?.borderColor = NSColor.separatorColor.cgColor
        box.layer?.backgroundColor = NSColor.textBackgroundColor.withAlphaComponent(0.6).cgColor
        box.layer?.masksToBounds = true
        textScroll.hasVerticalScroller = true
        textScroll.drawsBackground = false
        textScroll.documentView = textLabel
        textScroll.contentView.wantsLayer = true
        textScroll.contentView.layer?.masksToBounds = true
        observer = NotificationCenter.default.addObserver(
            forName: NSWindow.didChangeOcclusionStateNotification, object: panel, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.occlusionChanged() }
        }
    }

    // --- ConfirmShell -------------------------------------------------------------------------------------

    public func present(_ card: ConfirmCardModel.Card) {
        layout(card)
        let (pointer, screens, main) = screens()
        if let frame = CardPlacement.frame(
            pointer: pointer, screens: screens, main: main, size: ConfirmPanel.size)
        {
            panel.setFrame(frame, display: false)
        }
        // the only place the pop-up is shown (G-T5: never key, never activating)
        panel.orderFrontRegardless()
        occlusionChanged()
    }

    public func redraw(_ card: ConfirmCardModel.Card) {
        armed = card.armed && card.visible && !card.answered ? card.epoch : nil
        for button in buttons { button.render(armed: armed != nil) }
        status.stringValue = statusLine(card)
    }

    public func hide() {
        armed = nil
        for button in buttons { button.forgetPress() }
        panel.orderOut(nil)
    }

    func occlusionChanged() {
        onVisible(panel.isVisible && panel.occlusionState.contains(.visible))
    }

    // --- layout -------------------------------------------------------------------------------------------

    static let width = ConfirmPanel.size.width
    static let margin: CGFloat = 14
    static let lineHeight: CGFloat = 18

    func layout(_ card: ConfirmCardModel.Card) {
        for button in buttons { button.forgetPress() }  // a press on the last card never carries over
        for view in content.subviews { view.removeFromSuperview() }
        let show = card.show
        let inner = Self.width - 2 * Self.margin
        var y = Self.margin
        header.stringValue = show.tier == .must ? AppText.confirmHeader : AppText.headsUpHeader
        place(header, &y, width: inner)
        trusted = ConfirmText.trustedLines(show).map { line in
            let field = Self.label()
            field.stringValue = line
            place(field, &y, width: inner)
            return field
        }
        y += 6
        boxTitle.stringValue = AppText.untrustedTitle
        place(boxTitle, &y, width: inner)
        let boxTop = y
        let buttonsTop = ConfirmPanel.size.height - Self.margin - 32 - Self.lineHeight - 6
        box.frame = NSRect(x: Self.margin, y: boxTop, width: inner, height: max(60, buttonsTop - 8 - boxTop))
        content.addSubview(box)
        layoutBox(show, width: inner)
        buttons = card.buttons.map { kind in
            let button = ConfirmButton(kind: kind, title: ConfirmText.title(kind))
            button.armedEpoch = { [weak self] in self?.armed }
            button.onClick = { [weak self] button, epoch in self?.onClick(button, epoch) }
            button.observed = { [weak self] down, up, accepted in self?.observed(down, up, accepted) }
            return button
        }
        for (index, button) in buttons.enumerated() {
            button.frame = NSRect(
                x: Self.margin + CGFloat(index) * 132, y: buttonsTop, width: 120, height: 32)
            content.addSubview(button)
        }
        status.frame = NSRect(x: Self.margin, y: buttonsTop + 38, width: inner, height: Self.lineHeight)
        content.addSubview(status)
        redraw(card)
    }

    private func layoutBox(_ show: AppChannelCodec.ConfirmShow, width: CGFloat) {
        for view in box.subviews { view.removeFromSuperview() }
        var y: CGFloat = 6
        untrusted = ConfirmText.untrustedFields(show).map { line in
            let clip = FlippedView(frame: NSRect(x: 6, y: y, width: width - 12, height: Self.lineHeight))
            clip.wantsLayer = true
            clip.layer?.masksToBounds = true
            let field = Self.label()
            field.stringValue = line
            field.frame = clip.bounds
            field.lineBreakMode = .byTruncatingTail
            clip.addSubview(field)
            box.addSubview(clip)
            y += Self.lineHeight + 2
            return clip
        }
        textScroll.frame = NSRect(
            x: 6, y: y + 4, width: width - 12, height: max(20, box.frame.height - y - 10))
        textLabel.stringValue = CardText.capMarks(show.text)
        let size = textLabel.sizeThatFits(
            NSSize(width: textScroll.frame.width - 16, height: .greatestFiniteMagnitude))
        textLabel.frame = NSRect(x: 0, y: 0, width: textScroll.frame.width - 16, height: max(size.height, 18))
        box.addSubview(textScroll)
        untrusted.append(textScroll)
    }

    private func place(_ field: NSTextField, _ y: inout CGFloat, width: CGFloat) {
        field.frame = NSRect(x: Self.margin, y: y, width: width, height: Self.lineHeight)
        content.addSubview(field)
        y += Self.lineHeight + 2
    }

    private func statusLine(_ card: ConfirmCardModel.Card) -> String {
        var parts: [String] = []
        if card.show.waiting > 0 { parts.append(AppText.moreWaiting(card.show.waiting)) }
        parts.append(card.show.tier == .must ? AppText.mustHint : AppText.headsUpHint)
        return parts.joined(separator: " · ")
    }

    static func label(bold: Bool = false, mono: Bool = false) -> NSTextField {
        let field = NSTextField(labelWithString: "")
        field.isSelectable = false
        field.isEditable = false
        field.allowsEditingTextAttributes = false
        field.lineBreakMode = mono ? .byCharWrapping : .byTruncatingTail
        field.maximumNumberOfLines = mono ? 0 : 1
        field.font =
            mono
            ? .monospacedSystemFont(ofSize: 12, weight: .regular)
            : bold ? .boldSystemFont(ofSize: 13) : .systemFont(ofSize: 12)
        return field
    }

    static func liveScreens() -> (pointer: CGPoint, screens: [CardPlacement.Screen], main: Int?) {
        let all = NSScreen.screens
        let main = NSScreen.main.flatMap { screen in all.firstIndex { $0 === screen } }
        return (
            NSEvent.mouseLocation,
            all.map { CardPlacement.Screen(frame: $0.frame, visible: $0.visibleFrame) }, main
        )
    }
}

/// A top-down coordinate space for the fixed layout.
public final class FlippedView: NSView {
    override public var isFlipped: Bool { true }
}
