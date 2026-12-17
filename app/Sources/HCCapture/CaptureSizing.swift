import Foundation

/// An output size in pixels.
public struct PixelSize: Sendable, Equatable {
    public var width: Int
    public var height: Int

    public init(width: Int, height: Int) {
        self.width = width
        self.height = height
    }
}

public enum CaptureSizing {
    /// Pixels are `round(points × scale)`; a long edge over `maxLongEdge` scales both edges down to it
    /// (each at least 1). Never upscales. nil for non-finite, non-positive or huge (> 1,000,000) input,
    /// or a zero pixel edge.
    public static func fit(pointWidth: Double, pointHeight: Double, scale: Double, maxLongEdge: Int)
        -> PixelSize?
    {
        let limit = 1_000_000.0
        guard maxLongEdge >= 1, scale.isFinite, scale > 0, pointWidth.isFinite, pointHeight.isFinite,
            pointWidth > 0, pointHeight > 0, pointWidth <= limit, pointHeight <= limit
        else { return nil }
        let width = (pointWidth * scale).rounded()
        let height = (pointHeight * scale).rounded()
        guard width >= 1, height >= 1, width <= limit, height <= limit else { return nil }
        let long = max(width, height)
        guard long > Double(maxLongEdge) else { return PixelSize(width: Int(width), height: Int(height)) }
        let factor = Double(maxLongEdge) / long
        let fitted = { (edge: Double) in max(1, Int((edge * factor).rounded())) }
        return width >= height
            ? PixelSize(width: maxLongEdge, height: fitted(height))
            : PixelSize(width: fitted(width), height: maxLongEdge)
    }
}
