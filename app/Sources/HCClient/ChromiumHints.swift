import Foundation

/// ADR 0082 (hints data, docs/general-agent.md § 2): the Chromium-family browsers that build their web
/// accessibility tree only when `AXEnhancedUserInterface` is set on the app. Only makes pages readable sooner;
/// nothing is decided by it (the pixel route works without it). Mirrors the Chromium entries of
/// brain/hc/core/data/browsers.json; a channel suffix ("<id>.beta", "<id>.canary") matches its base id.
public enum ChromiumHints {
    public static let bundleIDs: [String] = [
        "com.google.chrome", "org.chromium.chromium", "com.microsoft.edgemac", "com.brave.browser",
        "company.thebrowser.browser", "com.vivaldi.vivaldi", "com.operasoftware.opera",
    ]

    public static func isChromium(_ bundleID: String?) -> Bool {
        guard let id = bundleID?.lowercased(), !id.isEmpty else { return false }
        return bundleIDs.contains { id == $0 || id.hasPrefix($0 + ".") }
    }
}
