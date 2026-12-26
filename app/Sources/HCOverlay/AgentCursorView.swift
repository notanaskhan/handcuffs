import AppKit

/// F069 § 2.2, restyled for Graphite (human 2026-12-22, docs/design.md "Cursor + highlight"): the character
/// cursor is the Tile, the same rounded square with one sharp corner as the menu-bar glyph. The sharp top-left
/// corner is the hot spot and sits on the view's centre (the point the brain sent); the body hangs down-right,
/// filled in the agent colour with a 2 pt white keyline, eyes narrowed (acting). It tilts −10° about the tip
/// while gliding. Around the hot spot, a 2 pt accent ring with a 12 % fill marks the target on arrival, then
/// fades. It is never an accessibility element.
/// vision-p2 (ADR 0076): beside the Tile it draws one short label ("Housefly · Clicking"): the brain's fixed
/// step template through the overlay `notice`, never screen text, at most `OverlayModel.labelMax` characters, in
/// a small rounded capsule (white text on the agent colour, legible on light and dark).
@MainActor
public final class AgentCursorView: NSView {
    /// Room for the 30 pt Tile and the ring around the hot spot (the centre), and the label to its right (the
    /// view stays centred on the hot spot, so it is as wide again to the left; that half is always clear).
    public static let size = NSSize(width: 600, height: 72)
    public static let labelFont = NSFont.systemFont(ofSize: 12, weight: .semibold)
    public static let tile: CGFloat = 30
    public static let ringRadius: CGFloat = 15

    public var colour: OverlayColour = .fallback {
        didSet { needsDisplay = true }
    }

    /// True while gliding: the Tile tilts −10° about its tip.
    public var flying = false {
        didSet { if flying != oldValue { needsDisplay = true } }
    }

    /// vision-p2: the step label beside the Tile (nil: none).
    public var label: String? {
        didSet { if label != oldValue { needsDisplay = true } }
    }

    let ring = CAShapeLayer()

    override public init(frame: NSRect) {
        super.init(frame: frame)
        setAccessibilityElement(false)
        wantsLayer = true
        ring.opacity = 0
        layer?.addSublayer(ring)
    }

    required init?(coder: NSCoder) { nil }

    override public var isOpaque: Bool { false }
    override public var isFlipped: Bool { true }

    /// The colour drawn: the agent's own, or Graphite's signal orange for the default agent colour.
    func fill() -> NSColor {
        guard colour == .fallback else {
            return NSColor(srgbRed: colour.red, green: colour.green, blue: colour.blue, alpha: 1)
        }
        let dark = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
        return dark ? OverlayColour.signalDark.ns : OverlayColour.signal.ns
    }

    override public func draw(_ dirtyRect: NSRect) {
        guard let ctx = NSGraphicsContext.current?.cgContext else { return }
        let tip = CGPoint(x: bounds.midX, y: bounds.midY)
        ctx.saveGState()
        if flying {
            ctx.translateBy(x: tip.x, y: tip.y)
            ctx.rotate(by: -10 * .pi / 180)
            ctx.translateBy(x: -tip.x, y: -tip.y)
        }
        let body = CGRect(x: tip.x, y: tip.y, width: Self.tile, height: Self.tile)
        ctx.setShadow(
            offset: CGSize(width: 0, height: 1), blur: 2, color: NSColor(white: 0, alpha: 0.35).cgColor)
        ctx.setFillColor(NSColor.white.cgColor)
        ctx.addPath(Self.tilePath(in: body))
        ctx.fillPath()  // the 2 pt keyline: the white Tile under the inset fill
        ctx.setShadow(offset: .zero, blur: 0, color: nil)
        let inner = body.insetBy(dx: 2, dy: 2)
        ctx.setFillColor(fill().cgColor)
        ctx.addPath(Self.tilePath(in: inner))
        ctx.fillPath()
        ctx.setStrokeColor(NSColor.white.cgColor)
        ctx.setLineWidth(2.4)
        ctx.setLineCap(.round)
        let w = inner.width
        for x in [0.36, 0.66] {  // narrowed eyes (acting)
            ctx.move(to: CGPoint(x: inner.minX + w * (x - 0.07), y: inner.minY + w * 0.46))
            ctx.addLine(to: CGPoint(x: inner.minX + w * (x + 0.07), y: inner.minY + w * 0.46))
        }
        ctx.strokePath()
        ctx.restoreGState()
        drawLabel(tip: tip)
    }

    /// The label capsule, starting 8 pt right of the Tile, vertically at its middle; clipped to the view.
    private func drawLabel(tip: CGPoint) {
        guard let label, !label.isEmpty else { return }
        let style = NSMutableParagraphStyle()
        style.lineBreakMode = .byTruncatingTail
        let attributes: [NSAttributedString.Key: Any] = [
            .font: Self.labelFont, .foregroundColor: NSColor.white, .paragraphStyle: style,
        ]
        let text = NSAttributedString(string: label, attributes: attributes)
        let x = tip.x + Self.tile + 8
        let room = max(0, bounds.maxX - x - 12)
        let width = min(ceil(text.size().width), room)
        let height = ceil(text.size().height)
        let capsule = CGRect(
            x: x, y: tip.y + Self.tile / 2 - height / 2 - 3, width: width + 14, height: height + 6)
        let path = NSBezierPath(
            roundedRect: capsule, xRadius: capsule.height / 2, yRadius: capsule.height / 2)
        fill().withAlphaComponent(0.92).setFill()
        path.fill()
        text.draw(
            with: capsule.insetBy(dx: 7, dy: 3),
            options: [.usesLineFragmentOrigin, .truncatesLastVisibleLine])
    }

    /// The Tile's outline: top-left corner sharp (the tip), the others rounded at 30 % of the width.
    static func tilePath(in r: CGRect) -> CGPath {
        let tip = r.width * 0.04
        let round = r.width * 0.30
        let corners = [
            (CGPoint(x: r.maxX, y: r.minY), CGPoint(x: r.maxX, y: r.maxY), round),
            (CGPoint(x: r.maxX, y: r.maxY), CGPoint(x: r.minX, y: r.maxY), round),
            (CGPoint(x: r.minX, y: r.maxY), CGPoint(x: r.minX, y: r.minY), round),
            (CGPoint(x: r.minX, y: r.minY), CGPoint(x: r.maxX, y: r.minY), tip),
        ]
        let p = CGMutablePath()
        p.move(to: CGPoint(x: r.minX + tip, y: r.minY))
        for (corner, next, radius) in corners {
            p.addArc(tangent1End: corner, tangent2End: next, radius: radius)
        }
        p.closeSubpath()
        return p
    }

    /// Marks the target on arrival: the ring scales 1.04 → 1.0 and fades in over 120 ms (Reduce Motion: a
    /// 100 ms fade only), holds while the action posts, then fades out over 150 ms.
    func markTarget(reduceMotion: Bool) {
        let accent = fill()
        let r = Self.ringRadius
        ring.frame = bounds
        ring.path = CGPath(
            ellipseIn: CGRect(x: bounds.midX - r, y: bounds.midY - r, width: 2 * r, height: 2 * r),
            transform: nil)
        ring.lineWidth = 2
        ring.strokeColor = accent.cgColor
        ring.fillColor = accent.withAlphaComponent(0.12).cgColor
        ring.removeAllAnimations()
        let total = 0.9
        let fadeIn = reduceMotion ? 0.10 : 0.12
        let fade = CAKeyframeAnimation(keyPath: "opacity")
        fade.values = [0, 1, 1, 0]
        fade.keyTimes = [0, NSNumber(value: fadeIn / total), NSNumber(value: (total - 0.15) / total), 1]
        fade.duration = total
        ring.add(fade, forKey: "mark")
        guard !reduceMotion else { return }
        let scale = CABasicAnimation(keyPath: "transform.scale")
        scale.fromValue = 1.04
        scale.toValue = 1.0
        scale.duration = 0.12
        scale.timingFunction = CAMediaTimingFunction(name: .easeOut)
        ring.add(scale, forKey: "settle")
    }

    /// Every hide: the ring goes at once (nothing animates on the stop path).
    func clearMark() {
        ring.removeAllAnimations()
        ring.opacity = 0
    }
}

extension OverlayColour {
    var ns: NSColor { NSColor(srgbRed: red, green: green, blue: blue, alpha: 1) }
}
