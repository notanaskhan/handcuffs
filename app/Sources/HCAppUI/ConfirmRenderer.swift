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
/// Graphite (human 2026-12-22): the same order and rules, drawn as a macOS-alert card: the Tile (needs you) and
/// a 14 pt title, the trusted lines in SF Mono on a raised box, the untrusted box under a small caption, the
/// countdown bottom-left and Cancel / Allow bottom-right. Only colours, fonts and frames changed here; the
/// buttons' click handling (ConfirmButton, ClickGate) and the panel's configuration are untouched.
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
    /// Graphite: the Tile in its needs-you state, and the raised box behind the trusted lines (plain views).
    public let tile = TileGlyphView(state: .needsYou)
    public let trustedBack = FlippedView()
    private var countdown: Timer?
    private var deadline: Double?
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
        panel.backgroundColor = .clear  // the card draws its own opaque, rounded surface
        panel.isOpaque = false
        content.wantsLayer = true
        box.wantsLayer = true
        box.layer?.borderWidth = 1
        box.layer?.cornerRadius = Graphite.controlRadius
        box.layer?.masksToBounds = true
        trustedBack.wantsLayer = true
        trustedBack.layer?.cornerRadius = Graphite.controlRadius
        content.layer?.cornerRadius = Graphite.panelRadius
        content.layer?.cornerCurve = .continuous
        content.layer?.borderWidth = 1
        content.layer?.masksToBounds = true
        paint()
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
        deadline = ProcessInfo.processInfo.systemUptime + Double(card.show.limitMs) / 1000
        countdown?.invalidate()
        countdown = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.tickCountdown() }
        }
        tickCountdown()
    }

    public func redraw(_ card: ConfirmCardModel.Card) {
        armed = card.armed && card.visible && !card.answered ? card.epoch : nil
        for button in buttons {
            button.render(armed: armed != nil)
            style(button)
        }
        shown = card
        status.stringValue = statusLine(card)
    }

    public func hide() {
        armed = nil
        for button in buttons { button.forgetPress() }
        panel.orderOut(nil)
        countdown?.invalidate()
        countdown = nil
        deadline = nil
    }

    private var shown: ConfirmCardModel.Card?

    private func tickCountdown() {
        guard let shown else { return }
        status.stringValue = statusLine(shown)
    }

    func occlusionChanged() {
        onVisible(panel.isVisible && panel.occlusionState.contains(.visible))
    }

    // --- layout ---------------------------------------------------------------------------------------------

    static let width = ConfirmPanel.size.width
    static let margin = Graphite.cardPadding
    static let lineHeight: CGFloat = 17
    static let buttonSize = NSSize(width: 92, height: 28)

    func layout(_ card: ConfirmCardModel.Card) {
        for button in buttons { button.forgetPress() }  // a press on the last card never carries over
        for view in content.subviews { view.removeFromSuperview() }
        paint()
        let show = card.show
        let inner = Self.width - 2 * Self.margin
        tile.frame = NSRect(x: Self.margin, y: Self.margin, width: 26, height: 26)
        content.addSubview(tile)
        header.stringValue = show.tier == .must ? AppText.confirmHeader : AppText.headsUpHeader
        header.frame = NSRect(x: Self.margin + 36, y: Self.margin + 3, width: inner - 36, height: 20)
        content.addSubview(header)
        var y = Self.margin + 26 + 12
        let backTop = y
        content.addSubview(trustedBack)
        y += 8
        trusted = ConfirmText.trustedLines(show).map { line in
            let field = Self.label(mono: true, wraps: false)
            field.stringValue = line
            field.frame = NSRect(x: Self.margin + 10, y: y, width: inner - 20, height: Self.lineHeight)
            content.addSubview(field)
            y += Self.lineHeight
            return field
        }
        y += 8
        trustedBack.frame = NSRect(x: Self.margin, y: backTop, width: inner, height: y - backTop)
        y += 12
        boxTitle.stringValue = AppText.untrustedTitle
        boxTitle.font = .systemFont(ofSize: 11, weight: .medium)
        place(boxTitle, &y, width: inner)
        let boxTop = y
        let buttonsTop = ConfirmPanel.size.height - Self.margin - Self.buttonSize.height
        box.frame = NSRect(x: Self.margin, y: boxTop, width: inner, height: max(60, buttonsTop - 12 - boxTop))
        content.addSubview(box)
        layoutBox(show, width: inner)
        buttons = card.buttons.map { kind in
            let button = ConfirmButton(kind: kind, title: ConfirmText.title(kind))
            button.armedEpoch = { [weak self] in self?.armed }
            button.onClick = { [weak self] button, epoch in self?.onClick(button, epoch) }
            button.observed = { [weak self] down, up, accepted in self?.observed(down, up, accepted) }
            return button
        }
        // Graphite: the primary choice (Allow / Go now) sits at the far right, the other just left of it.
        var x = Self.width - Self.margin
        for button in buttons {
            x -= Self.buttonSize.width
            button.frame = NSRect(origin: NSPoint(x: x, y: buttonsTop), size: Self.buttonSize)
            content.addSubview(button)
            x -= 8
        }
        status.frame = NSRect(
            x: Self.margin, y: buttonsTop + 6, width: x - Self.margin - 8, height: Self.lineHeight)
        status.textColor = Graphite.text3
        content.addSubview(status)
        redraw(card)
    }

    /// Graphite colours, read again on every layout (the system appearance may have changed).
    private func paint() {
        content.effectiveAppearance.performAsCurrentDrawingAppearance {
            content.layer?.backgroundColor = Graphite.surface.cgColor
            content.layer?.borderColor = Graphite.hairline.cgColor
            trustedBack.layer?.backgroundColor = Graphite.raised.cgColor
            box.layer?.borderColor = Graphite.hairline.cgColor
            box.layer?.backgroundColor = Graphite.surface.cgColor
        }
        header.textColor = Graphite.text
        boxTitle.textColor = Graphite.text3
        tile.needsDisplay = true
    }

    /// Graphite button look over ConfirmButton's own render (which keeps the 45 % opacity until armed).
    private func style(_ button: ConfirmButton) {
        let primary = button.kind == .yes || button.kind == .now
        content.effectiveAppearance.performAsCurrentDrawingAppearance {
            button.layer?.cornerRadius = Graphite.controlRadius
            button.layer?.backgroundColor = (primary ? Graphite.accent : Graphite.raised).cgColor
            button.layer?.borderColor = (primary ? NSColor.clear : Graphite.hairline).cgColor
        }
        button.titleLabel.font = .systemFont(ofSize: 13, weight: primary ? .semibold : .regular)
        button.titleLabel.textColor = primary ? Graphite.onAccent : Graphite.text
        button.titleLabel.frame = button.bounds.insetBy(dx: 4, dy: 5)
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
        let left = deadline.map { max(0, Int(($0 - ProcessInfo.processInfo.systemUptime).rounded(.up))) }
        switch (card.show.tier, left) {
        case (.must, let s?): parts.append(AppText.cancelsIn(s))
        case (.headsUp, let s?): parts.append(AppText.goesAheadIn(s))
        case (.must, nil): parts.append(AppText.mustHint)
        case (.headsUp, nil): parts.append(AppText.headsUpHint)
        }
        return parts.joined(separator: " · ")
    }

    static func label(bold: Bool = false, mono: Bool = false, wraps: Bool = true) -> NSTextField {
        let field = NSTextField(labelWithString: "")
        field.isSelectable = false
        field.isEditable = false
        field.allowsEditingTextAttributes = false
        field.lineBreakMode = mono && wraps ? .byCharWrapping : .byTruncatingTail
        field.maximumNumberOfLines = mono && wraps ? 0 : 1
        field.textColor = Graphite.text
        field.font =
            mono
            ? .monospacedSystemFont(ofSize: 11.5, weight: .regular)
            : bold ? .systemFont(ofSize: 14, weight: .semibold) : .systemFont(ofSize: 12)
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
