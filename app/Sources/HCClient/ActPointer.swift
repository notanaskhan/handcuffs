import Foundation
import HCAccess
import HCInput
import HCProtocol
import HCReach

/// pointer-click (ADR 0071): what the real-pointer click fallback reads, as closures, so `PointerClick` runs on
/// fakes in tests and on the real backends in `ActWiring` only. Reads only: the click itself goes through the
/// executor's `HeldLedger` (the one poster), and `warp` only puts the user's pointer back where it was.
public struct ActPointerIO: Sendable {
    public var available: Bool
    /// The element's AX frame (`kAXPosition` + `kAXSize`, global top-left points); nil when unreadable.
    public var frame: @Sendable (AXNode) -> AXRect?
    /// The frame of the element's `kAXWindow`; nil when it has none or it is unreadable.
    public var windowFrame: @Sendable (AXNode) -> AXRect?
    /// Active display bounds (same global space); empty when unreadable.
    public var displays: @Sendable () -> [Rect]
    /// Every on-screen window, front to back (window server); nil when unreadable.
    public var windowStack: @Sendable () -> [WindowFacts]?
    /// `AXUIElementCopyElementAtPosition` on the pid's application element (hit-test in window z-order).
    public var hit: @Sendable (Int32, InputPoint) -> AXNode?
    /// The element's `kAXParent`; nil at the top or when unreadable.
    public var parent: @Sendable (AXNode) -> AXNode?
    /// Whether a node a click passes through is inert (`PointerAim.inert` over its role and action names).
    public var inert: @Sendable (AXNode) -> Bool
    /// The pointer's position now (global top-left); nil when unreadable.
    public var location: @Sendable () -> InputPoint?
    /// Puts the pointer at the point without posting any event (`CGWarpMouseCursorPosition`); true when done.
    public var warp: @Sendable (InputPoint) -> Bool
    /// Milliseconds since the user last moved, dragged or scrolled the mouse (HID system state).
    public var msSinceUserMouse: @Sendable () -> Int
    /// Our own process ids (the overlay's windows are looked through, every other own window blocks).
    public var own: Set<Int32>

    public init(
        frame: @escaping @Sendable (AXNode) -> AXRect?, windowFrame: @escaping @Sendable (AXNode) -> AXRect?,
        displays: @escaping @Sendable () -> [Rect], windowStack: @escaping @Sendable () -> [WindowFacts]?,
        hit: @escaping @Sendable (Int32, InputPoint) -> AXNode?,
        parent: @escaping @Sendable (AXNode) -> AXNode?, inert: @escaping @Sendable (AXNode) -> Bool,
        location: @escaping @Sendable () -> InputPoint?, warp: @escaping @Sendable (InputPoint) -> Bool,
        msSinceUserMouse: @escaping @Sendable () -> Int, own: Set<Int32>
    ) {
        available = true
        self.frame = frame
        self.windowFrame = windowFrame
        self.displays = displays
        self.windowStack = windowStack
        self.hit = hit
        self.parent = parent
        self.inert = inert
        self.location = location
        self.warp = warp
        self.msSinceUserMouse = msSinceUserMouse
        self.own = own
    }

    private init() {
        available = false
        frame = { _ in nil }
        windowFrame = { _ in nil }
        displays = { [] }
        windowStack = { nil }
        hit = { _, _ in nil }
        parent = { _ in nil }
        inert = { _ in false }
        location = { nil }
        warp = { _ in false }
        msSinceUserMouse = { 0 }
        own = []
    }

    /// No pointer backend: the fallback never runs (the tap stays `failed/unsupported`).
    public static let unavailable = ActPointerIO()
}
