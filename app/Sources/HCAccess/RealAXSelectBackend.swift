import ApplicationServices
import Foundation

// pointer-click (ADR 0071): the click ladder's one selection write, `kAXSelectedAttribute = true` on a row or a
// cell the tap targets (a Music/Finder/Mail sidebar row, a list or table row): the native "click" for selectable
// items. Compiled, never called by tests. It writes nothing else, performs no action and never uses the
// system-wide element. Docs (checked 2026-12-23, developer.apple.com):
// - AXUIElementSetAttributeValue (macOS 10.2+):
//   https://developer.apple.com/documentation/applicationservices/1460434-axuielementsetattributevalue
// - kAXSelectedAttribute ("Indicates whether the element is selected"), AXAttributeConstants.h:
//   https://developer.apple.com/documentation/applicationservices/kaxselectedattribute
public struct RealAXSelectBackend: AXSelectBackend, Sendable {
    public init() {}

    public func select(_ node: AXNode) throws {
        guard let handle = node.handle(as: AXElementHandle.self) else {
            throw AXBackendError(code: AXError.illegalArgument.rawValue)
        }
        let error = AXUIElementSetAttributeValue(
            handle.element, kAXSelectedAttribute as CFString, kCFBooleanTrue)
        guard error == .success else { throw AXBackendError(code: error.rawValue) }
    }
}
