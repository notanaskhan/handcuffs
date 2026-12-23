import Foundation
import HCCapture
import HCInput
import HCProtocol

/// vision-p2 (ADR 0076): one labelled control of the front window, as AX read it (global top-left points).
public struct CuRawControl: Sendable, Equatable {
    public var role: String
    public var label: String
    public var center: InputPoint

    public init(role: String, label: String, center: InputPoint) {
        self.role = role
        self.label = label
        self.center = center
    }
}

/// vision-p2: what AX says about the front window for the screen context (a hint for the model; the gate never
/// reads it). Every text here is untrusted screen data (the brain fences it).
public struct CuWindowContext: Sendable, Equatable {
    public var title: String?
    /// A browser's address text as AX read it (the screen reduces it with `CuContext.urlSummary`).
    public var url: String?
    public var controls: [CuRawControl]

    public init(title: String?, url: String?, controls: [CuRawControl]) {
        self.title = title
        self.url = url
        self.controls = controls
    }
}

/// vision-p2: the pure parts of the screen context and the private-window check (unit-tested on fakes).
public enum CuContext {
    public static let maxControls = 25
    public static let titleMax = 200
    public static let urlMax = 300
    public static let labelMax = 80
    /// The control roles worth naming to the model (buttons, links, fields, checkboxes, tabs, menus, pop-ups).
    public static let controlRoles: Set<String> = [
        "AXButton", "AXLink", "AXTextField", "AXSearchField", "AXTextArea", "AXComboBox", "AXCheckBox",
        "AXRadioButton", "AXTab", "AXMenuButton", "AXPopUpButton", "AXMenuItem", "AXDisclosureTriangle",
    ]

    /// Up to `maxControls` controls in shot pixels, in reading order as given, labelled, on the shot, each
    /// (role, label, point) once.
    public static func controls(_ raw: [CuRawControl], shot: ShotFrame) -> [ScreenControl] {
        var out: [ScreenControl] = []
        for control in raw where out.count < maxControls {
            guard controlRoles.contains(control.role),
                let label = CuService.cap(trimmed(control.label), labelMax),
                let point = ScreenMap.toShot(x: control.center.x, y: control.center.y, in: shot)
            else { continue }
            let item = ScreenControl(role: control.role, label: label, x: point.x, y: point.y)
            if !out.contains(item) { out.append(item) }
        }
        return out
    }

    /// An address-bar or page URL as `host/path` (no scheme, userinfo, query or fragment), http(s) only; a bare
    /// `host.tld/path` (how Safari and Chrome show it) counts as https. Nil for anything else.
    public static func urlSummary(_ text: String?) -> String? {
        guard let raw = text.map(trimmed), !raw.isEmpty, raw.count <= 4096, !raw.contains(" ") else {
            return nil
        }
        let full = raw.contains("://") ? raw : "https://" + raw
        guard let parts = URLComponents(string: full), let scheme = parts.scheme?.lowercased(),
            scheme == "http" || scheme == "https", parts.user == nil, parts.password == nil,
            let host = parts.host, host.contains("."), !host.hasPrefix("."), !host.hasSuffix(".")
        else { return nil }
        let path = parts.path == "/" ? "" : parts.path
        return CuService.cap(host.lowercased() + path, urlMax)
    }

    /// A web URL the client may open: http or https, a host, no userinfo.
    public static func webURL(_ text: String?) -> URL? {
        guard let text, !text.isEmpty, text.count <= 4000, let parts = URLComponents(string: text),
            let scheme = parts.scheme?.lowercased(), scheme == "http" || scheme == "https",
            parts.user == nil, parts.password == nil, let host = parts.host, !host.isEmpty
        else { return nil }
        return parts.url
    }

    // MARK: - private browsing windows (heuristic; ADR 0076: verify on the VM)

    /// Browsers whose private windows are recognised (casefolded bundle ids).
    public static let browsers: Set<String> = [
        "com.apple.safari", "com.apple.safaritechnologypreview", "com.google.chrome",
        "com.google.chrome.beta",
        "com.google.chrome.canary", "com.microsoft.edgemac", "com.brave.browser",
        "company.thebrowser.browser",
        "org.mozilla.firefox", "org.mozilla.firefoxdeveloperedition", "com.vivaldi.vivaldi",
        "com.operasoftware.opera",
        "org.chromium.chromium",
    ]
    static let privateTitleEndings = [
        "— private browsing", "- private browsing", "(private browsing)", "- private", "— private",
        "(incognito)", "- incognito", "inprivate", "(private)",
    ]
    static let privateMarkers: Set<String> = ["incognito", "private", "private browsing", "inprivate"]

    public static func isBrowser(_ bundleID: String?) -> Bool {
        bundleID.map { browsers.contains($0.lowercased()) } ?? false
    }

    /// Whether a browser window reads as private: its title ends with a private-browsing suffix, or a toolbar
    /// element outside the page (never web content) is labelled exactly like the private-mode badge. Text can
    /// only make this stricter (no capture), never allow anything.
    public static func isPrivate(bundleID: String?, title: String?, toolbarLabels: [String]) -> Bool {
        guard isBrowser(bundleID) else { return false }
        if let title = title.map({ trimmed($0).lowercased() }),
            privateTitleEndings.contains(where: { title.hasSuffix($0) })
        {
            return true
        }
        return toolbarLabels.contains { privateMarkers.contains(trimmed($0).lowercased()) }
    }

    static func trimmed(_ text: String) -> String { text.trimmingCharacters(in: .whitespacesAndNewlines) }
}
