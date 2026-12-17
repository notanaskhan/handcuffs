import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

public enum EncodeError: Error, Equatable, Sendable {
    /// Every quality on the ladder is still over `maxBytes`.
    case tooLarge
    /// The image could not be redrawn or ImageIO could not finalize the JPEG.
    case encodeFailed
}

public struct EncodedJPEG: Sendable, Equatable {
    public var data: Data
    public var pixelWidth: Int
    public var pixelHeight: Int
    public var quality: Double
}

/// Downscale (only when needed) and JPEG-encode in memory. No metadata, no thumbnail, no file.
/// Bounded work: at most one redraw plus `limits.qualities.count` encodes.
public enum FrameEncoder {
    public static func encode(
        _ image: CGImage, limits: CaptureLimits, attempt: (Double) -> Void = { _ in }
    ) throws(EncodeError) -> EncodedJPEG {
        let bounded = try bounded(image, maxLongEdge: limits.maxLongEdge)
        for quality in limits.qualities {
            attempt(quality)
            let data = try jpeg(bounded, quality: quality)
            if data.count <= limits.maxBytes {
                return EncodedJPEG(
                    data: data, pixelWidth: bounded.width, pixelHeight: bounded.height, quality: quality)
            }
        }
        throw .tooLarge
    }

    /// Defence in depth: a backend that ignored the requested size is redrawn to fit.
    static func bounded(_ image: CGImage, maxLongEdge: Int) throws(EncodeError) -> CGImage {
        guard max(image.width, image.height) > maxLongEdge else { return image }
        guard
            let size = CaptureSizing.fit(
                pointWidth: Double(image.width), pointHeight: Double(image.height), scale: 1,
                maxLongEdge: maxLongEdge),
            let space = CGColorSpace(name: CGColorSpace.sRGB),
            let ctx = CGContext(
                data: nil, width: size.width, height: size.height, bitsPerComponent: 8, bytesPerRow: 0,
                space: space, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
        else { throw .encodeFailed }
        ctx.interpolationQuality = .high
        ctx.draw(image, in: CGRect(x: 0, y: 0, width: size.width, height: size.height))
        guard let redrawn = ctx.makeImage() else { throw .encodeFailed }
        return redrawn
    }

    static func jpeg(_ image: CGImage, quality: Double) throws(EncodeError) -> Data {
        let data = NSMutableData()
        guard
            let destination = CGImageDestinationCreateWithData(
                data, UTType.jpeg.identifier as CFString, 1, nil)
        else { throw .encodeFailed }
        let properties = [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary
        CGImageDestinationAddImage(destination, image, properties)
        guard CGImageDestinationFinalize(destination) else { throw .encodeFailed }
        return data as Data
    }
}
