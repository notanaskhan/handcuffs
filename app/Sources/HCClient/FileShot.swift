import CoreGraphics
import Foundation
import HCProtocol
import ImageIO
import UniformTypeIdentifiers

/// file-tools (ADR 0079): `screenshot {to_folder, window}`: a PNG of the front window or the whole screen in a
/// confined folder. The capture goes through the same exclusions as every `screen` (handcuffs' own windows,
/// password managers and hard-deny apps are left out; the service refuses a private window or an excluded app
/// in front first). The file gets a fresh name ("Screenshot 2026-12-24 at 10.30.15.png", then " 2" …).
extension FileTools {
    static let shotName: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd 'at' HH.mm.ss"
        return f
    }()

    /// `capture`: the front window or the whole screen with the capture exclusions, nil when it can't be had.
    public func screenshot(
        _ args: FileArgs, held: @escaping Held, capture: (FileWindow) async -> CGImage?
    ) async -> Outcome {
        guard args.op == .screenshot, args.judged != nil, let raw = one(args) else {
            return .failure(.unsupported)
        }
        let resolved = confine.resolve(raw, mustExist: true, allowHome: true)
        guard case .success(let folder) = resolved else { return .failure(resolved.failureReason) }
        var isDir: ObjCBool = false
        guard fm.fileExists(atPath: folder, isDirectory: &isDir), isDir.boolValue else {
            return .failure(.notFound)
        }
        guard let image = await capture(args.window ?? .front) else { return .failure(.failed) }
        // the folder may have changed while the capture ran: confine again right before the write
        guard case .success(folder) = confine.resolve(raw, mustExist: true, allowHome: true) else {
            return .failure(.stale)
        }
        let path = unique(
            in: folder, base: "Screenshot " + Self.shotName.string(from: world.now()), ext: "png")
        guard confine.confined(path, allowHome: false) else { return .failure(.offLimits) }
        if let why = held() { return .failure(why) }
        guard Self.writePNG(image, to: path) else { return .failure(.failed) }
        return .success(FileOutcome(undo: Self.undo([(nil, path)])))
    }

    /// ImageIO: CGImageDestinationCreateWithURL + AddImage + Finalize (a new file; never over an existing one).
    static func writePNG(_ image: CGImage, to path: String) -> Bool {
        let url = URL(fileURLWithPath: path) as CFURL
        guard let dest = CGImageDestinationCreateWithURL(url, UTType.png.identifier as CFString, 1, nil)
        else {
            return false
        }
        CGImageDestinationAddImage(dest, image, nil)
        return CGImageDestinationFinalize(dest)
    }
}
