import AppKit
import ApplicationServices
import Foundation
import HCReach

// fix-f053-activation (contract addendum docs/sprints/F053-activation.md § 4): the two probe-only rungs, test
// tooling for the manual check only. Never linked into hc-client (an executable target's file), never used by
// the engine (ActivationRung has no case for them); BringForwardScan lets only this file name their APIs, once.
// Docs checked 2026-12-18 (SDK 27.3 headers; developer.apple.com):
// - AXUIElementSetAttributeValue / kAXFrontmostAttribute (AXUIElement.h, AXAttributeConstants.h):
//   https://developer.apple.com/documentation/applicationservices/1460434-axuielementsetattributevalue
//   https://developer.apple.com/documentation/applicationservices/kaxfrontmostattribute
// - NSWorkspace.openApplication(at:configuration:completionHandler:), OpenConfiguration.activates ("Bring the
//   application instance to the foreground. Defaults to YES"), addsToRecentItems:
//   https://developer.apple.com/documentation/appkit/nsworkspace/openapplication(at:configuration:completionhandler:)

enum ProbeOnlyRungs {
    /// Makes the one request of `rung` for `target`; true if it was made. Never launches: a pid that isn't a
    /// live, regular app with a bundle URL makes no request.
    static func request(_ rung: ProbeRung, target: Int32, home: Int32) -> Bool {
        guard let app = NSRunningApplication(processIdentifier: target), !app.isTerminated,
            app.activationPolicy == .regular, target != home
        else { return false }
        switch rung {
        case .axFrontmost: return axFrontmost(target)
        case .workspaceOpen: return workspaceOpen(app)
        case .fromSource, .plain: return false  // the production rungs go through RealActivator.probe
        }
    }

    /// C1: ask the app, through Accessibility, to be frontmost (element timeout 50 ms, this element only).
    private static func axFrontmost(_ pid: Int32) -> Bool {
        let element = AXUIElementCreateApplication(pid)
        _ = AXUIElementSetMessagingTimeout(element, 0.050)
        return AXUIElementSetAttributeValue(element, kAXFrontmostAttribute as CFString, kCFBooleanTrue)
            == .success
    }

    /// C2: LaunchServices with `activates`, for the running app's own bundle URL only; the running app is checked
    /// again right before, so a quit app is never relaunched by the probe.
    private static func workspaceOpen(_ app: NSRunningApplication) -> Bool {
        guard let url = app.bundleURL, !app.isTerminated else { return false }
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.activates = true
        configuration.addsToRecentItems = false
        configuration.createsNewApplicationInstance = false
        let workspace = NSWorkspace.shared
        workspace.openApplication(at: url, configuration: configuration) { _, _ in }
        return true
    }
}
