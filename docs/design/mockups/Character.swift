// Design mockups only. The character for each direction, drawn as vector paths.
import SwiftUI

enum CharState: String, CaseIterable {
    case idle, listening, thinking, acting, needsYou = "needs you", done, stopped
}

/// Graphite's character "Tile": a rounded square whose top-left corner is sharp. That corner is the pointer tip,
/// so the same shape works as menu-bar glyph and on-screen cursor.
struct TileShape: Shape {
    func path(in r: CGRect) -> Path {
        let c = r.width * 0.30
        return UnevenRoundedRectangle(topLeadingRadius: r.width * 0.04, bottomLeadingRadius: c,
                                      bottomTrailingRadius: c, topTrailingRadius: c, style: .continuous).path(in: r)
    }
}

/// Ink's character "Nib": the classic arrow pointer, made a little stouter, with one eye.
struct NibShape: Shape {
    func path(in r: CGRect) -> Path {
        let pts: [CGPoint] = [(0.16, 0.04), (0.16, 0.86), (0.37, 0.67), (0.52, 0.96), (0.66, 0.89),
                              (0.52, 0.61), (0.82, 0.61)].map { CGPoint(x: r.minX + $0.0 * r.width, y: r.minY + $0.1 * r.height) }
        var p = Path()
        p.addLines(pts)
        p.closeSubpath()
        return p
    }
}

struct CharacterView: View {
    let dir: Direction
    let state: CharState
    let size: CGFloat
    let ink: Color       // body colour (menu-bar ink, or accent when used as cursor)
    let cut: Color       // eye/cutout colour (background)
    let badge: Color     // the only colour in the menu bar: needs-you badge
    var outline: Color? = nil

    var body: some View {
        Canvas { ctx, sz in
            let r = CGRect(origin: .zero, size: sz).insetBy(dx: sz.width * 0.08, dy: sz.height * 0.08)
            dir == .graphite ? drawTile(&ctx, r) : drawNib(&ctx, r)
        }
        .frame(width: size, height: size)
    }

    private func dot(_ ctx: inout GraphicsContext, _ c: CGPoint, _ rad: CGFloat, _ col: Color) {
        ctx.fill(Path(ellipseIn: CGRect(x: c.x - rad, y: c.y - rad, width: rad * 2, height: rad * 2)), with: .color(col))
    }
    private func line(_ ctx: inout GraphicsContext, _ a: CGPoint, _ b: CGPoint, _ w: CGFloat, _ col: Color) {
        var p = Path(); p.move(to: a); p.addLine(to: b)
        ctx.stroke(p, with: .color(col), style: StrokeStyle(lineWidth: w, lineCap: .round))
    }
    private func happy(_ ctx: inout GraphicsContext, _ c: CGPoint, _ w: CGFloat, _ lw: CGFloat, _ col: Color) {
        var p = Path()
        p.move(to: CGPoint(x: c.x - w, y: c.y + w * 0.4))
        p.addQuadCurve(to: CGPoint(x: c.x + w, y: c.y + w * 0.4), control: CGPoint(x: c.x, y: c.y - w * 0.9))
        ctx.stroke(p, with: .color(col), style: StrokeStyle(lineWidth: lw, lineCap: .round))
    }

    private func drawTile(_ ctx: inout GraphicsContext, _ r0: CGRect) {
        var r = r0
        let u = r.width
        if state == .acting {
            ctx.translateBy(x: r.midX, y: r.midY); ctx.rotate(by: .degrees(-10)); ctx.translateBy(x: -r.midX, y: -r.midY)
        }
        if state == .thinking || state == .listening { r = r.insetBy(dx: u * 0.04, dy: u * 0.04).offsetBy(dx: -u * 0.05, dy: u * 0.04) }
        let w = r.width
        let shape = TileShape().path(in: r)
        if state == .stopped {
            ctx.stroke(shape, with: .color(ink), lineWidth: max(1.2, w * 0.09))
        } else {
            ctx.fill(shape, with: .color(ink))
            if let o = outline { ctx.stroke(shape, with: .color(o), lineWidth: max(1.5, w * 0.08)) }
        }
        let eyeCol = state == .stopped ? ink : cut
        let ey = r.minY + w * 0.44
        let ex1 = r.minX + w * 0.36, ex2 = r.minX + w * 0.66
        let ew = max(1.2, w * 0.10)
        switch state {
        case .idle, .listening:
            for x in [ex1, ex2] { line(&ctx, CGPoint(x: x, y: ey - w * 0.07), CGPoint(x: x, y: ey + w * 0.07), ew, eyeCol) }
            if state == .listening {
                let hs: [CGFloat] = [0.06, 0.11, 0.07]
                for (i, h) in hs.enumerated() {
                    let x = r.minX + w * (0.40 + CGFloat(i) * 0.11)
                    line(&ctx, CGPoint(x: x, y: r.minY + w * 0.74 - w * h), CGPoint(x: x, y: r.minY + w * 0.74 + w * h), ew * 0.8, eyeCol)
                }
            }
        case .thinking:
            for x in [ex1, ex2] { dot(&ctx, CGPoint(x: x + w * 0.05, y: ey - w * 0.06), ew * 0.6, eyeCol) }
            dot(&ctx, CGPoint(x: r.maxX + w * 0.08, y: r.minY + w * 0.02), w * 0.07, ink)
        case .acting:
            for x in [ex1, ex2] { line(&ctx, CGPoint(x: x - w * 0.06, y: ey), CGPoint(x: x + w * 0.06, y: ey), ew, eyeCol) }
        case .needsYou:
            for x in [ex1, ex2] { dot(&ctx, CGPoint(x: x, y: ey), ew * 0.85, eyeCol) }
            dot(&ctx, CGPoint(x: r.maxX - w * 0.02, y: r.minY + w * 0.04), w * 0.20, cut)
            dot(&ctx, CGPoint(x: r.maxX - w * 0.02, y: r.minY + w * 0.04), w * 0.14, badge)
        case .done:
            for x in [ex1, ex2] { happy(&ctx, CGPoint(x: x, y: ey), w * 0.08, ew * 0.8, eyeCol) }
        case .stopped:
            for x in [ex1, ex2] { line(&ctx, CGPoint(x: x - w * 0.06, y: ey), CGPoint(x: x + w * 0.06, y: ey), ew * 0.9, eyeCol) }
        }
    }

    private func drawNib(_ ctx: inout GraphicsContext, _ r0: CGRect) {
        let r = r0
        let w = r.width
        if state == .acting {
            ctx.translateBy(x: r.midX, y: r.midY); ctx.rotate(by: .degrees(-12)); ctx.translateBy(x: -r.midX, y: -r.midY)
        }
        let shape = NibShape().path(in: r)
        if state == .stopped {
            ctx.stroke(shape, with: .color(ink), style: StrokeStyle(lineWidth: max(1.2, w * 0.08), lineJoin: .round))
        } else {
            ctx.fill(shape, with: .color(ink))
            ctx.stroke(shape, with: .color(ink), style: StrokeStyle(lineWidth: w * 0.04, lineJoin: .round))
            if let o = outline { ctx.stroke(shape, with: .color(o), style: StrokeStyle(lineWidth: max(1.5, w * 0.07), lineJoin: .round)) }
        }
        let eye = CGPoint(x: r.minX + w * 0.33, y: r.minY + w * 0.44)
        let er = max(1.0, w * 0.075)
        let eyeCol = state == .stopped ? ink : cut
        switch state {
        case .idle: dot(&ctx, eye, er, eyeCol)
        case .listening:
            dot(&ctx, eye, er, eyeCol)
            for (i, rad) in [w * 0.16, w * 0.28].enumerated() {
                var p = Path()
                p.addArc(center: CGPoint(x: r.minX + w * 0.62, y: r.minY + w * 0.30), radius: rad,
                         startAngle: .degrees(-50), endAngle: .degrees(20), clockwise: false)
                ctx.stroke(p, with: .color(ink.opacity(i == 0 ? 1 : 0.6)), style: StrokeStyle(lineWidth: max(1, w * 0.07), lineCap: .round))
            }
        case .thinking:
            dot(&ctx, CGPoint(x: eye.x + w * 0.03, y: eye.y - w * 0.06), er * 0.8, eyeCol)
            for i in 0..<3 { dot(&ctx, CGPoint(x: r.minX + w * (0.58 + CGFloat(i) * 0.14), y: r.minY + w * 0.20), w * 0.055, ink) }
        case .acting:
            line(&ctx, CGPoint(x: eye.x - w * 0.06, y: eye.y), CGPoint(x: eye.x + w * 0.06, y: eye.y), er * 1.3, eyeCol)
            for i in 0..<2 {
                let y = r.minY + w * (0.42 + CGFloat(i) * 0.16)
                line(&ctx, CGPoint(x: r.minX - w * 0.10, y: y), CGPoint(x: r.minX + w * 0.04, y: y), max(1, w * 0.06), ink.opacity(0.7))
            }
        case .needsYou:
            dot(&ctx, eye, er * 1.15, eyeCol)
            dot(&ctx, CGPoint(x: r.minX + w * 0.78, y: r.minY + w * 0.18), w * 0.19, cut)
            dot(&ctx, CGPoint(x: r.minX + w * 0.78, y: r.minY + w * 0.18), w * 0.13, badge)
        case .done: happy(&ctx, eye, w * 0.08, er * 1.0, eyeCol)
        case .stopped:
            line(&ctx, CGPoint(x: eye.x - w * 0.06, y: eye.y), CGPoint(x: eye.x + w * 0.06, y: eye.y), er * 1.0, eyeCol)
        }
    }
}
