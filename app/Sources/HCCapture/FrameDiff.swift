import CoreGraphics
import Foundation

/// A rectangle in image pixels, origin top-left.
public struct PixelRect: Sendable, Equatable {
    public var x: Int
    public var y: Int
    public var width: Int
    public var height: Int

    public init(x: Int, y: Int, width: Int, height: Int) {
        self.x = x
        self.y = y
        self.width = width
        self.height = height
    }
}

/// Pure frame comparison for the manual occlusion check: a 16×16 grid of per-cell means.
public enum FrameDiff {
    public enum Verdict: Sendable, Equatable {
        case same
        case differs(cells: Int)
        case sizeMismatch
    }

    public enum Occlusion: Sendable, Equatable {
        /// Covered cells match the base: the occluded content came through.
        case captured
        /// Covered cells match the occluder colour: the occluder was composited in.
        case composited
        case inconclusive
    }

    public struct OcclusionVerdict: Sendable, Equatable {
        public var outcome: Occlusion
        /// Grid cells fully inside the covered rect.
        public var cells: Int
    }

    static let grid = 16
    /// Mean-luma difference (0–255) under which a cell counts as unchanged.
    static let lumaTolerance = 12.0
    /// Per-channel distance (0–255) under which a cell counts as the occluder colour.
    static let colourTolerance = 24.0

    public static func grid(_ a: CGImage, _ b: CGImage) -> Verdict {
        guard a.width == b.width, a.height == b.height, let left = cells(a), let right = cells(b) else {
            return .sizeMismatch
        }
        let changed = zip(left, right).filter { abs($0.luma - $1.luma) > lumaTolerance }.count
        return changed == 0 ? .same : .differs(cells: changed)
    }

    /// Judges only the cells fully inside `region`.
    public static func occlusion(
        base: CGImage, occluded: CGImage, region: PixelRect, occluder: (UInt8, UInt8, UInt8)
    ) -> OcclusionVerdict {
        guard base.width == occluded.width, base.height == occluded.height, let before = cells(base),
            let after = cells(occluded)
        else { return OcclusionVerdict(outcome: .inconclusive, cells: 0) }
        let inside = (0..<before.count).filter { index in
            let cell = bounds(index, width: base.width, height: base.height)
            return cell.x >= region.x && cell.y >= region.y && cell.x + cell.width <= region.x + region.width
                && cell.y + cell.height <= region.y + region.height
        }
        guard !inside.isEmpty else { return OcclusionVerdict(outcome: .inconclusive, cells: 0) }
        let target = [Double(occluder.0), Double(occluder.1), Double(occluder.2)]
        let unchanged = inside.allSatisfy { abs(before[$0].luma - after[$0].luma) <= lumaTolerance }
        let painted = inside.allSatisfy { index in
            zip(after[index].rgb, target).allSatisfy { abs($0 - $1) <= colourTolerance }
        }
        let outcome: Occlusion =
            unchanged && !painted ? .captured : painted && !unchanged ? .composited : .inconclusive
        return OcclusionVerdict(outcome: outcome, cells: inside.count)
    }

    struct Cell {
        var rgb: [Double]
        var luma: Double { 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2] }
    }

    static func bounds(_ index: Int, width: Int, height: Int) -> PixelRect {
        let column = index % grid
        let row = index / grid
        let x0 = column * width / grid
        let y0 = row * height / grid
        return PixelRect(
            x: x0, y: y0, width: (column + 1) * width / grid - x0, height: (row + 1) * height / grid - y0)
    }

    /// Mean RGB per grid cell, row-major from the top-left; nil when the image can't be drawn.
    static func cells(_ image: CGImage) -> [Cell]? {
        let width = image.width
        let height = image.height
        guard width >= grid, height >= grid, let space = CGColorSpace(name: CGColorSpace.sRGB),
            let ctx = CGContext(
                data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
                space: space, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
        else { return nil }
        ctx.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
        guard let data = ctx.data else { return nil }
        let bytes = data.assumingMemoryBound(to: UInt8.self)
        return (0..<grid * grid).map { index in
            let cell = bounds(index, width: width, height: height)
            var sums = [0.0, 0.0, 0.0]
            for y in cell.y..<cell.y + cell.height {
                for x in cell.x..<cell.x + cell.width {
                    let offset = y * width * 4 + x * 4
                    for channel in 0..<3 { sums[channel] += Double(bytes[offset + channel]) }
                }
            }
            let count = Double(max(1, cell.width * cell.height))
            return Cell(rgb: sums.map { $0 / count })
        }
    }
}
