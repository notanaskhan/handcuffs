import AppKit
import HCAppCore

/// Graphite's character "Tile": a rounded square whose top-left corner is sharp (that corner is the pointer
/// tip), with two vertical-capsule eyes. One drawing for the menu-bar glyph and the panels, in a y-down
/// CGContext. `cut` nil punches the eyes out (template images); otherwise they are painted in `cut`.
public enum TileDrawing {
    public struct Look {
        public var ink: CGColor
        public var cut: CGColor?
        public var badge: CGColor?
        /// Listening: the mic level 0…1 (the bars follow it); nil draws the static glyph (Reduce Motion).
        public var level: Double?
        /// Thinking: the dot's opacity (it pulses 1 → 0.3).
        public var dot: Double = 1
        /// Idle: eyes closed for the 80 ms blink.
        public var blink = false
    }

    /// The Tile's outline in `r`.
    public static func path(in r: CGRect) -> CGPath {
        let tip = r.width * 0.04
        let round = r.width * 0.30
        let p = CGMutablePath()
        p.move(to: CGPoint(x: r.minX + tip, y: r.minY))
        p.addArc(
            tangent1End: CGPoint(x: r.maxX, y: r.minY), tangent2End: CGPoint(x: r.maxX, y: r.maxY),
            radius: round)
        p.addArc(
            tangent1End: CGPoint(x: r.maxX, y: r.maxY), tangent2End: CGPoint(x: r.minX, y: r.maxY),
            radius: round)
        p.addArc(
            tangent1End: CGPoint(x: r.minX, y: r.maxY), tangent2End: CGPoint(x: r.minX, y: r.minY),
            radius: round)
        p.addArc(
            tangent1End: CGPoint(x: r.minX, y: r.minY), tangent2End: CGPoint(x: r.maxX, y: r.minY),
            radius: tip)
        p.closeSubpath()
        return p
    }

    /// Draws the Tile for `state` filling `bounds` (with an 8 % margin for the tilt and the badge).
    public static func draw(_ state: TileState, in ctx: CGContext, bounds: CGRect, look: Look) {
        ctx.saveGState()
        defer { ctx.restoreGState() }
        var r = bounds.insetBy(dx: bounds.width * 0.08, dy: bounds.height * 0.08)
        if state == .acting {
            ctx.translateBy(x: r.midX, y: r.midY)
            ctx.rotate(by: -10 * .pi / 180)
            ctx.translateBy(x: -r.midX, y: -r.midY)
        }
        if state == .thinking || state == .listening {
            let u = r.width
            r = r.insetBy(dx: u * 0.04, dy: u * 0.04).offsetBy(dx: -u * 0.05, dy: u * 0.04)
        }
        let w = r.width
        let shape = path(in: r)
        ctx.setFillColor(look.ink)
        ctx.setStrokeColor(look.ink)
        if state == .stopped {
            ctx.setLineWidth(max(1.2, w * 0.09))
            ctx.addPath(shape)
            ctx.strokePath()
        } else {
            ctx.addPath(shape)
            ctx.fillPath()
        }
        let marks = state == .stopped ? look.ink : look.cut
        features(state, ctx, r, look, marks: marks)
    }

    private static func features(
        _ state: TileState, _ ctx: CGContext, _ r: CGRect, _ look: Look, marks: CGColor?
    ) {
        let w = r.width
        let eyeY = r.minY + w * 0.44
        let eyes = [r.minX + w * 0.36, r.minX + w * 0.66]
        let weight = max(1.2, w * 0.10)
        let mark = Marker(ctx: ctx, colour: marks)
        switch state {
        case .idle, .listening:
            for x in eyes {
                if look.blink && state == .idle {
                    mark.line(
                        CGPoint(x: x - w * 0.04, y: eyeY), CGPoint(x: x + w * 0.04, y: eyeY), weight * 0.8)
                } else {
                    mark.line(CGPoint(x: x, y: eyeY - w * 0.07), CGPoint(x: x, y: eyeY + w * 0.07), weight)
                }
            }
            if state == .listening {
                let level = look.level ?? 0.6
                let heights: [Double] = [0.06, 0.11, 0.07]
                for (i, h) in heights.enumerated() {
                    let x = r.minX + w * (0.40 + CGFloat(i) * 0.11)
                    let half = w * CGFloat(h * (0.5 + level))
                    let mouth = r.minY + w * 0.74
                    mark.line(CGPoint(x: x, y: mouth - half), CGPoint(x: x, y: mouth + half), weight * 0.8)
                }
            }
        case .thinking:
            for x in eyes { mark.dot(CGPoint(x: x + w * 0.05, y: eyeY - w * 0.06), weight * 0.6) }
            ctx.setFillColor(look.ink.copy(alpha: look.ink.alpha * look.dot) ?? look.ink)
            ctx.fillEllipse(in: circle(CGPoint(x: r.maxX + w * 0.08, y: r.minY + w * 0.02), w * 0.07))
        case .acting, .stopped:
            for x in eyes {
                mark.line(CGPoint(x: x - w * 0.06, y: eyeY), CGPoint(x: x + w * 0.06, y: eyeY), weight * 0.95)
            }
        case .needsYou:
            for x in eyes { mark.dot(CGPoint(x: x, y: eyeY), weight * 0.85) }
            let corner = CGPoint(x: r.maxX - w * 0.02, y: r.minY + w * 0.04)
            mark.dot(corner, w * 0.21)
            if let badge = look.badge {
                ctx.setFillColor(badge)
                ctx.fillEllipse(in: circle(corner, w * 0.15))
            }
        case .done:
            for x in eyes {
                let p = CGMutablePath()
                p.move(to: CGPoint(x: x - w * 0.08, y: eyeY + w * 0.03))
                p.addQuadCurve(
                    to: CGPoint(x: x + w * 0.08, y: eyeY + w * 0.03),
                    control: CGPoint(x: x, y: eyeY - w * 0.07))
                mark.stroke(p, weight * 0.8)
            }
        }
    }

    static func circle(_ c: CGPoint, _ radius: CGFloat) -> CGRect {
        CGRect(x: c.x - radius, y: c.y - radius, width: radius * 2, height: radius * 2)
    }

    /// Paints marks in a colour, or punches them out (clear blend) when the colour is nil.
    struct Marker {
        let ctx: CGContext
        let colour: CGColor?

        private func begin() {
            if let colour {
                ctx.setBlendMode(.normal)
                ctx.setFillColor(colour)
                ctx.setStrokeColor(colour)
            } else {
                ctx.setBlendMode(.clear)
            }
        }

        func line(_ a: CGPoint, _ b: CGPoint, _ width: CGFloat) {
            let p = CGMutablePath()
            p.move(to: a)
            p.addLine(to: b)
            stroke(p, width)
        }

        func stroke(_ p: CGPath, _ width: CGFloat) {
            ctx.saveGState()
            begin()
            ctx.setLineWidth(width)
            ctx.setLineCap(.round)
            ctx.addPath(p)
            ctx.strokePath()
            ctx.restoreGState()
        }

        func dot(_ c: CGPoint, _ radius: CGFloat) {
            ctx.saveGState()
            begin()
            ctx.fillEllipse(in: TileDrawing.circle(c, radius))
            ctx.restoreGState()
        }
    }
}
