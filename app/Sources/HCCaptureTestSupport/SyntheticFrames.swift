import CoreGraphics
import Foundation

/// Deterministic in-memory test images (no real screen content, ever). Pixels are sRGB, 8-bit, opaque.
public enum SyntheticFrames {
    /// Each pixel from a fixed-seed xorshift: the worst case for JPEG size.
    public static func noise(_ width: Int, _ height: Int, seed: UInt64 = 0x9E37_79B9_7F4A_7C15) -> CGImage {
        var state = seed
        return render(width, height) { _, _ in
            state ^= state << 13
            state ^= state >> 7
            state ^= state << 17
            return (UInt8(state & 255), UInt8((state >> 8) & 255), UInt8((state >> 16) & 255))
        }
    }

    /// Flat panels, a sidebar, rules and dark "text" bars: shaped like an app window.
    public static func ui(_ width: Int, _ height: Int) -> CGImage {
        render(width, height) { x, y in
            let sidebar = x < width / 5
            let row = y % 40
            let rule = row == 39
            let text = row > 12 && row < 24 && (x / 7) % 9 != 8 && (x % (width / 3 + 1)) < width / 4
            if rule { return (210, 210, 214) }
            if text { return (40, 40, 48) }
            return sidebar ? (236, 236, 240) : (252, 252, 252)
        }
    }

    /// One grey value everywhere.
    public static func solid(_ width: Int, _ height: Int, grey: UInt8) -> CGImage {
        render(width, height) { _, _ in (grey, grey, grey) }
    }

    /// `base` with the pixel rect (x, y from the top-left) filled with one colour.
    public static func filled(
        _ base: CGImage, x: Int, y: Int, width: Int, height: Int, rgb: (UInt8, UInt8, UInt8)
    ) -> CGImage {
        let ctx = context(base.width, base.height)
        ctx.draw(base, in: CGRect(x: 0, y: 0, width: base.width, height: base.height))
        ctx.setFillColor(
            CGColor(
                srgbRed: CGFloat(rgb.0) / 255, green: CGFloat(rgb.1) / 255, blue: CGFloat(rgb.2) / 255,
                alpha: 1))
        ctx.fill(CGRect(x: x, y: base.height - y - height, width: width, height: height))
        guard let image = ctx.makeImage() else { preconditionFailure("synthetic frame") }
        return image
    }

    /// Fills every pixel (x, y from the top-left) from `pixel`.
    static func render(_ width: Int, _ height: Int, pixel: (Int, Int) -> (UInt8, UInt8, UInt8)) -> CGImage {
        let ctx = context(width, height)
        guard let data = ctx.data else { preconditionFailure("synthetic frame") }
        let bytes = data.assumingMemoryBound(to: UInt8.self)
        let stride = ctx.bytesPerRow
        for y in 0..<height {
            for x in 0..<width {
                let (r, g, b) = pixel(x, y)
                let offset = y * stride + x * 4
                bytes[offset] = r
                bytes[offset + 1] = g
                bytes[offset + 2] = b
                bytes[offset + 3] = 255
            }
        }
        guard let image = ctx.makeImage() else { preconditionFailure("synthetic frame") }
        return image
    }

    private static func context(_ width: Int, _ height: Int) -> CGContext {
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
            let ctx = CGContext(
                data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0, space: space,
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { preconditionFailure("synthetic frame") }
        return ctx
    }
}
