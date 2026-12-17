import CryptoKit
import Foundation

/// One step of a row's AX path: its normalized role and its index among the siblings with that role
/// that the walker iterated at that level (ADR 0008). The window itself is never a step.
public struct AXPathStep: Equatable, Hashable, Sendable {
    /// Role used for siblings whose role is unknown (the read failed, or they were skipped unread).
    public static let unknownRole = "?"

    public var role: String
    public var index: Int

    public init(role: String, index: Int) {
        self.role = Self.normalizedRole(role)
        self.index = index
    }

    /// `"?"` when the role was never learned (nil) or is `"?"`; else the wire role through
    /// `AXRoles.normalized` (`^[A-Za-z]{1,64}$`, else `AXUnknown`, so `""` is `AXUnknown`). No caller
    /// (replay, MCP) can put `#` or `/` into a path and alias another.
    public static func normalizedRole(_ role: String?) -> String {
        guard let role, role != unknownRole else { return unknownRole }
        return AXRoles.normalized(role)
    }

    /// The step for the sibling at `position` in `roles`, the list the walker iterated at that level.
    public static func step(at position: Int, among roles: [String?]) -> AXPathStep {
        var counter = AXPathCounter()
        for role in roles[..<position] { counter.count(role) }
        return counter.step(for: roles[position])
    }
}

/// Per-level sibling counts by normalized role: the one helper the walker and `AXPathStep.step` share.
public struct AXPathCounter: Equatable, Sendable {
    private var counts: [String: Int] = [:]

    public init() {}

    /// The step for the next sibling with `role` (nil: unknown, counted under `?`).
    public func step(for role: String?) -> AXPathStep {
        let name = AXPathStep.normalizedRole(role)
        return AXPathStep(role: name, index: counts[name, default: 0])
    }

    /// Counts one iterated sibling, whatever happened to it.
    public mutating func count(_ role: String?) {
        counts[AXPathStep.normalizedRole(role), default: 0] += 1
    }
}

/// Everything a fingerprint is made from (ADR 0008). Never holds an editable or secure row's value.
public struct FingerprintInput: Equatable, Sendable {
    /// The root window's title (its label: title > description > help), capped; empty when none. It tells
    /// same-layout windows apart without depending on z-order; a rename changes every fingerprint in it.
    public var window: String
    /// The normalized wire role, `"?"` when unknown.
    public var role: String
    /// Capped to 2,000 scalars; empty when the row has none.
    public var label: String
    /// Window-relative clamped frame; nil when the row has none.
    public var frame: WalkFrame?
    /// Capped staleness text (see `contentInput`); empty when none.
    public var content: String
    /// From the window's first child down to the row.
    public var path: [AXPathStep]

    public init(
        role: String, label: String?, frame: WalkFrame?, content: String?, path: [AXPathStep],
        window: String? = nil
    ) {
        self.window = WalkNormalize.cap(window ?? "")
        self.role = AXPathStep.normalizedRole(role)
        self.label = WalkNormalize.cap(label ?? "")
        self.frame = frame
        self.content = WalkNormalize.cap(content ?? "")
        self.path = path
    }

    /// The input for one row, applying the content rule. `frame` must already be window-relative.
    public static func row(
        role: String, label: String?, value: String?, near: String?, childText: String?, frame: WalkFrame?,
        path: [AXPathStep], editable: Bool, secure: Bool, window: String? = nil
    ) -> FingerprintInput {
        let content = contentInput(
            role: role, label: label, value: value, near: near, childText: childText, editable: editable,
            secure: secure)
        return FingerprintInput(
            role: role, label: label, frame: frame, content: content, path: path, window: window)
    }

    /// The content rule (F025 Rev 2 item 7, Rev 2.1). Editable or secure rows have none, whatever else
    /// they hold, so typing never changes a fingerprint and secrets never enter it. Otherwise the value;
    /// with no value and no label, an `AXRow`/`AXCell` takes its first child static text (falling back to
    /// near text) and any other row its near text.
    public static func contentInput(
        role: String, label: String?, value: String?, near: String?, childText: String?, editable: Bool,
        secure: Bool
    ) -> String? {
        if editable || secure { return nil }
        if let value, !value.isEmpty { return WalkNormalize.cap(value) }
        guard label?.isEmpty ?? true else { return nil }
        let text = rowLikeRoles.contains(role) ? (childText ?? near) : near
        return text.map(WalkNormalize.cap)
    }

    /// Row origin minus window origin, clamped to the schema's coordinate range; size unchanged.
    public static func windowRelative(_ frame: WalkFrame, windowX: Int, windowY: Int) -> WalkFrame {
        let limit = Int(WalkNormalize.coordinateLimit)
        func clamp(_ value: Int) -> Int { min(max(value, -limit), limit) }
        return WalkFrame(x: clamp(frame.x - windowX), y: clamp(frame.y - windowY), w: frame.w, h: frame.h)
    }

    static let rowLikeRoles: Set<String> = ["AXRow", "AXCell"]
}

/// Element fingerprints: `fp_` + the first 8 bytes of SHA-256 over the canonical encoding, lowercase hex
/// (schema `^fp_[0-9a-f]{16}$`). An exact identity token: the act path re-verifies a target by this exact
/// value, found exactly once in a fresh walk (ADR 0038, superseding ADR 0008's tolerance). Uses CryptoKit
/// `SHA256` (macOS 10.15+):
/// https://developer.apple.com/documentation/cryptokit/sha256
public enum Fingerprint {
    /// Domain tag, the first canonical field.
    public static let tag = "hcfp2"
    /// Frame bucket size in points.
    public static let bucketSize = 8

    public static func make(_ input: FingerprintInput) -> String {
        let digest = SHA256.hash(data: canonical(input))
        return "fp_" + digest.prefix(8).map { String(format: "%02x", $0) }.joined()
    }

    /// UTF-8 fields, each after a 4-byte big-endian length: tag, window, role, label, frame bucket, content,
    /// path. Roles are normalized and text capped again here, since the input's fields are mutable.
    public static func canonical(_ input: FingerprintInput) -> Data {
        let path = input.path.map { "\(AXPathStep.normalizedRole($0.role))#\($0.index)" }
            .joined(separator: "/")
        let fields = [
            tag, WalkNormalize.cap(input.window), AXPathStep.normalizedRole(input.role),
            WalkNormalize.cap(input.label), bucketField(input.frame), WalkNormalize.cap(input.content), path,
        ]
        var data = Data()
        for field in fields {
            let bytes = Data(field.utf8)
            withUnsafeBytes(of: UInt32(bytes.count).bigEndian) { data.append(contentsOf: $0) }
            data.append(bytes)
        }
        return data
    }

    /// Floor division by `bucketSize`, so -1 → -1 (not 0). A move across an edge changes the bucket even
    /// by one point (103 → 104); a 2-point move inside a bucket keeps it. Re-verify is exact (ADR 0038): a
    /// move across an edge reads `stale` and the brain re-plans from a fresh look.
    public static func bucket(_ value: Int) -> Int {
        let quotient = value / bucketSize
        return value % bucketSize != 0 && value < 0 ? quotient - 1 : quotient
    }

    /// `"x,y,w,h"` buckets in base 10, or `"-"` when there is no frame.
    static func bucketField(_ frame: WalkFrame?) -> String {
        guard let frame else { return "-" }
        return [frame.x, frame.y, frame.w, frame.h].map { String(bucket($0)) }.joined(separator: ",")
    }
}
