import Foundation

/// The pure refusal checks, in contract order. Everything fails closed.
public enum CapturePolicy {
    /// Steps 1–3, before any backend call: private mode, our own process, an unresolved target.
    public static func admit(_ request: CaptureRequest, privacy: CapturePrivacy, own: OwnProcesses)
        -> CaptureRefusal?
    {
        let claim = request.claim
        switch privacy {
        case .off: break
        case .refuseAll: return .privateMode
        case .only(let app): if !same(claim.bundleID, app) { return .privateMode }
        }
        if let pid = claim.pid, own.pids.contains(pid) { return .ownWindow }
        if own.bundleIDs.contains(where: { same($0, claim.bundleID) }) { return .ownWindow }
        guard let pid = claim.pid, pid > 0, isBundleID(claim.bundleID) else { return .unknownTarget }
        return nil
    }

    /// Steps 5–7 over the full listing: pick the window, re-check it belongs to the claim (and the
    /// private app), is not ours, and is on screen on the normal layer.
    public static func select(
        _ request: CaptureRequest, windows: [CaptureWindow], privacy: CapturePrivacy, own: OwnProcesses
    ) -> Result<CaptureWindow, CaptureRefusal> {
        let claim = request.claim
        let window: CaptureWindow
        switch pick(request, windows: windows) {
        case .success(let picked): window = picked
        case .failure(let refusal): return .failure(refusal)
        }
        guard window.ownerPID == claim.pid, let bundle = window.ownerBundleID, same(bundle, claim.bundleID)
        else { return .failure(.notClaimedApp) }
        switch privacy {
        case .off: break
        case .refuseAll: return .failure(.privateMode)
        case .only(let app): if !same(bundle, app) { return .failure(.privateMode) }
        }
        if let pid = window.ownerPID, own.pids.contains(pid) { return .failure(.ownWindow) }
        if own.bundleIDs.contains(where: { same($0, bundle) }) { return .failure(.ownWindow) }
        guard window.isOnScreen, window.layer == 0 else { return .failure(.offScreen) }
        return .success(window)
    }

    /// Step 5's choice: an exact id anywhere in the listing, else the claimed pid's window with the
    /// walk's frame, else its single layer-0 window.
    private static func pick(_ request: CaptureRequest, windows: [CaptureWindow])
        -> Result<CaptureWindow, CaptureRefusal>
    {
        if let id = request.windowID {
            guard let window = windows.first(where: { $0.windowID == id }) else { return .failure(.notFound) }
            return .success(window)
        }
        let mine = windows.filter { $0.ownerPID != nil && $0.ownerPID == request.claim.pid }
        let candidates: [CaptureWindow]
        if let frame = request.windowFrame {
            candidates = mine.filter { rounded($0.frame) == rounded(frame) }
        } else {
            candidates = mine.filter { $0.layer == 0 }
        }
        guard let first = candidates.first else { return .failure(.notFound) }
        return candidates.count == 1 ? .success(first) : .failure(.ambiguousWindow)
    }

    private static func rounded(_ rect: CaptureRect) -> [Double] {
        [rect.x, rect.y, rect.w, rect.h].map { $0.isFinite ? $0.rounded() : .nan }
    }

    /// Byte-for-byte equality (Swift's `==` on String uses canonical equivalence).
    public static func same(_ lhs: String, _ rhs: String) -> Bool {
        lhs.utf8.elementsEqual(rhs.utf8)
    }

    /// The wire's `bundle_id`: 1 to 255 of `A-Z a-z 0-9 . -`. Same rule as HCClient's `PrivateLatch`.
    public static func isBundleID(_ text: String) -> Bool {
        let bytes = Array(text.utf8)
        guard (1...255).contains(bytes.count) else { return false }
        return bytes.allSatisfy { byte in
            (0x41...0x5A).contains(byte) || (0x61...0x7A).contains(byte) || (0x30...0x39).contains(byte)
                || byte == 0x2E || byte == 0x2D
        }
    }
}
