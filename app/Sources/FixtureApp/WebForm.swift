import AppKit
import FixtureKit
import SwiftUI
import WebKit

/// A WKWebView showing the bundled local form.html. It loads nothing from the network: the HTML comes from
/// the resource bundle via `loadHTMLString(_:baseURL: nil)` and every other navigation is cancelled.
struct WebFormView: NSViewRepresentable {
    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        let webView = WKWebView(frame: .zero, configuration: configuration)
        webView.navigationDelegate = context.coordinator
        webView.setAccessibilityIdentifier(FixtureCatalog.web.id)
        webView.setAccessibilityLabel(FixtureCatalog.web.label)
        webView.loadHTMLString(FormResource.html(), baseURL: nil)
        return webView
    }

    func updateNSView(_ webView: WKWebView, context: Context) {}

    /// Allows only the initial `about:` load of the bundled HTML.
    @MainActor final class Coordinator: NSObject, WKNavigationDelegate {
        func webView(
            _ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
            decisionHandler: @escaping @MainActor @Sendable (WKNavigationActionPolicy) -> Void
        ) {
            let scheme = navigationAction.request.url?.scheme ?? "about"
            decisionHandler(scheme == "about" ? .allow : .cancel)
        }
    }
}

/// Finds form.html: in `FixtureApp.app/Contents/Resources/<bundle>` (made by `make fixture`), otherwise in the
/// SwiftPM resource bundle next to the built executable (`Bundle.module`).
enum FormResource {
    static let bundleName = "handcuffs_FixtureApp.bundle"

    static func html() -> String {
        let candidates = [
            Bundle.main.resourceURL?.appendingPathComponent(bundleName),
            Bundle.main.executableURL?.deletingLastPathComponent().appendingPathComponent(bundleName),
        ]
        for case let url? in candidates {
            if let bundle = Bundle(url: url), let html = read(bundle) { return html }
        }
        return read(Bundle.module) ?? "<p>form.html missing</p>"
    }

    private static func read(_ bundle: Bundle) -> String? {
        guard let url = bundle.url(forResource: "form", withExtension: "html") else { return nil }
        return try? String(contentsOf: url, encoding: .utf8)
    }
}
