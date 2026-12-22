import Foundation

/// F049: the act path's accessibility calls (contract § 2.5). Separate from the walk's read-only
/// `AXBackend`: the walk can never write. Each method is one IPC call to the app on an element whose
/// messaging timeout the caller set first (per element, never the system-wide element; ADR 0024).
public protocol AXEditBackend {
    /// `kAXFocusedUIElementAttribute` of the app element; nil when there is none.
    func focusedElement(of app: AXNode) throws -> AXNode?
    /// `AXUIElementGetPid`: the process that owns the element (a SecurityAgent sheet is another pid).
    func ownerPID(of node: AXNode) throws -> Int32?
    /// `kAXSelectedTextRangeAttribute` as (location, length) in UTF-16 units; nil when unsupported.
    func selectedRange(of node: AXNode) throws -> (location: Int, length: Int)?
    /// `AXUIElementIsAttributeSettable(kAXSelectedTextAttribute)`.
    func canSetSelectedText(_ node: AXNode) throws -> Bool
    /// Sets `kAXSelectedTextAttribute`: replaces the (empty) selection with `text` at the insertion point.
    func setSelectedText(_ node: AXNode, _ text: String) throws
    /// The element's value attribute as a string, cut at `maxUTF16` units; nil when it isn't a string.
    func stringValue(of node: AXNode, maxUTF16: Int) throws -> String?
    /// F058: `AXUIElementIsAttributeSettable(kAXSelectedTextRangeAttribute)`.
    func canSetSelectedRange(_ node: AXNode) throws -> Bool
    /// F058: sets `kAXSelectedTextRangeAttribute` to an `AXValue` of type CFRange (UTF-16 units).
    func setSelectedRange(_ node: AXNode, location: Int, length: Int) throws
    /// F060 focus-first: sets `kAXFocusedAttribute` to true (the element takes keyboard focus).
    func setFocused(_ node: AXNode) throws
}
