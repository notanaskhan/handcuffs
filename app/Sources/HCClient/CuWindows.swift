import Foundation

/// sys-controls (ADR 0078): the `window` tool's view of the OS, as closures so tests run it on fakes. The real
/// closures are `CuWindowAX.live` (Accessibility on the target app's focused window, NSRunningApplication,
/// NSScreen), built only by `CuWiring`, compiled and never run by tests.
public struct CuWindows: Sendable {
    /// The pid of the running regular app with exactly this bundle id, or nil.
    public var runningPid: @Sendable (String) -> Int32?
    /// Every running regular (Dock) app.
    public var regularApps: @Sendable () -> [CuApp]
    /// The app's focused (else main) window, or nil.
    public var window: @Sendable (Int32) -> CuWindowState?
    /// The displays, main first, in global top-left points.
    public var displays: @Sendable () -> [CuDisplay]
    /// Moves and resizes the app's focused window.
    public var setFrame: @Sendable (Int32, CuRect) -> Bool
    /// Enters or leaves full screen on the app's focused window.
    public var setFullScreen: @Sendable (Int32, Bool) -> Bool
    /// Minimizes the app's focused window into the Dock.
    public var minimize: @Sendable (Int32) -> Bool
    /// Hides the app (reversible: its Dock icon or ⌘Tab shows it again).
    public var hide: @Sendable (Int32) -> Bool
    /// fix-actions: how many of the app's windows read minimized (AXMinimized), or nil when unreadable.
    public var minimizedCount: @Sendable (Int32) -> Int?
    /// fix-actions: presses the focused window's own minimize button (AXPress, the act path's press seam).
    public var pressMinimize: @Sendable (Int32) -> Bool

    public init(
        runningPid: @escaping @Sendable (String) -> Int32?, regularApps: @escaping @Sendable () -> [CuApp],
        window: @escaping @Sendable (Int32) -> CuWindowState?,
        displays: @escaping @Sendable () -> [CuDisplay],
        setFrame: @escaping @Sendable (Int32, CuRect) -> Bool,
        setFullScreen: @escaping @Sendable (Int32, Bool) -> Bool,
        minimize: @escaping @Sendable (Int32) -> Bool,
        hide: @escaping @Sendable (Int32) -> Bool,
        minimizedCount: @escaping @Sendable (Int32) -> Int? = { _ in nil },
        pressMinimize: @escaping @Sendable (Int32) -> Bool = { _ in false }
    ) {
        self.runningPid = runningPid
        self.regularApps = regularApps
        self.window = window
        self.displays = displays
        self.setFrame = setFrame
        self.setFullScreen = setFullScreen
        self.minimize = minimize
        self.hide = hide
        self.minimizedCount = minimizedCount
        self.pressMinimize = pressMinimize
    }

    /// No windows and no effects (every write refuses).
    public static let none = CuWindows(
        runningPid: { _ in nil }, regularApps: { [] }, window: { _ in nil }, displays: { [] },
        setFrame: { _, _ in false }, setFullScreen: { _, _ in false }, minimize: { _ in false },
        hide: { _ in false })
}
