import Foundation
import HCAccess
import HCProtocol

/// v1.29 native press (docs/engine/plan.md § 10.5 keeps real clicks for web content): AXPress on native
/// controls that list it, and on menu bar commands, which are pressed only from their open menu.
extension MapActor {
    static let menuOpenMs = 600

    /// A menu command always; a native control (outside any web area) of a kind whose AXPress is reliable
    /// when it lists AXPress. Rows, cells and fields get a real click.
    func pressesNatively(_ el: MapElement) -> Bool {
        if el.menu { return true }
        guard el.native, MapRoles.nativePress.contains(el.role) else { return false }
        return ax.actions(el.node)?.contains("AXPress") == true
    }

    /// A native control's AXPress (`pressesNatively`), else the real click.
    func pressOrClick(
        _ el: MapElement, _ judged: MapJudged, _ snap: MapSnapshot, _ passed: CuChecks.Passed, _ pid: Int32,
        _ timings: inout MapTimings
    ) -> InputReason? {
        if pressesNatively(el) { return nativePress(el, judged, passed, pid) }
        return click(el, judged, snap, passed, pid, &timings)
    }

    /// One AXPress on the judged native control, behind the same checks as a click's first event (the user's
    /// input, the latch, Live and the fence; still the judged element; still the front app; security review
    /// MEDIUM: not under a sheet or another window of the app). A menu command goes through `pressMenu`.
    func nativePress(_ el: MapElement, _ judged: MapJudged, _ passed: CuChecks.Passed, _ pid: Int32)
        -> InputReason?
    {
        if el.menu { return pressMenu(el, judged, passed, pid) }
        if let refusal = input.held(passed) { return refusal }
        guard same(el.node, judged), world.frontApp()?.pid == pid else { return .stale }
        if covered(el.node, pid) { return .covered }
        return pressed(axPress(el.node))
    }

    /// What one AXPress came to. Security review MEDIUM: only an answer that says nothing was done is a
    /// refusal; `cannotComplete` and any other error may have pressed, so the verifier judges (never retried).
    func pressed(_ code: PressCode) -> InputReason? {
        switch code {
        case .success, .cannotComplete, .other: return nil
        case .invalidElement: return .stale
        case .actionUnsupported, .notImplemented: return .unsupported
        }
    }

    /// Whether the target's window is not the one in front: it has a sheet, or another window of the app (a
    /// modal panel) has the focus. A target whose window can't be found counts as covered.
    func covered(_ node: AXNode, _ pid: Int32) -> Bool {
        var up: AXNode? = node
        var root: (AXNode, String)?
        for _ in 0..<40 {
            guard let at = up else { break }
            let role = ax.read(at).role
            if role == "AXWindow" || role == "AXSheet" {
                root = (at, role ?? "")
                break
            }
            up = ax.parent(at)
        }
        guard let (window, role) = root else { return true }
        if role == "AXWindow",
            (ax.children(window, max: 64) ?? []).contains(where: { ax.read($0).role == "AXSheet" })
        {
            return true
        }
        guard let front = ax.focusedWindow(ax.application(pid: pid)) else { return false }
        return front != window && !(role == "AXSheet" && ax.parent(window) == front)
    }

    /// Security review MEDIUM: a closed menu's item may be stale (AppKit validates items as their menu opens),
    /// so its menu bar item (and submenu) is opened first, the item read again (same name, still enabled),
    /// then pressed; on any refusal the menus are closed again.
    func pressMenu(_ el: MapElement, _ judged: MapJudged, _ passed: CuChecks.Passed, _ pid: Int32)
        -> InputReason?
    {
        var chain: [AXNode] = []
        var up = ax.parent(el.node)
        for _ in 0..<8 {
            guard let at = up else { break }
            let role = ax.read(at).role
            if role == "AXMenuBarItem" || role == "AXMenuItem" { chain.insert(at, at: 0) }
            if role == "AXMenuBarItem" { break }
            up = ax.parent(at)
        }
        if el.role == "AXMenuBarItem" { chain = [] }  // the menu itself: its press opens it
        guard el.role == "AXMenuBarItem" || chain.first.map({ ax.read($0).role == "AXMenuBarItem" }) == true
        else { return .stale }
        var opened = false
        func refuse(_ why: InputReason) -> InputReason {
            if opened { closeMenus(chain, passed, pid) }
            return why
        }
        for owner in chain where !showing(owner) {
            if let refusal = input.held(passed) { return refuse(refusal) }
            guard world.frontApp()?.pid == pid else { return refuse(.stale) }
            if let why = pressed(axPress(owner)) { return refuse(why) }
            opened = true
            var waited = 0
            while !showing(owner) {
                if waited >= Self.menuOpenMs { return refuse(.stale) }
                world.sleepMs(Self.pointGapMs)
                waited += Self.pointGapMs
            }
        }
        if let refusal = input.held(passed) { return refuse(refusal) }
        guard same(el.node, judged), world.frontApp()?.pid == pid else { return refuse(.stale) }
        if ax.read(el.node).enabled == false { return refuse(.disabled) }
        return pressed(axPress(el.node))
    }

    /// Whether a menu owner's menu is showing (an open menu has a usable frame).
    func showing(_ owner: AXNode) -> Bool {
        (ax.children(owner, max: 4) ?? []).contains { kid in
            let r = ax.read(kid)
            return r.role == "AXMenu" && r.frame?.isUsable == true
        }
    }

    /// Escape until the outermost menu is gone (at most once per level).
    func closeMenus(_ chain: [AXNode], _ passed: CuChecks.Passed, _ pid: Int32) {
        guard let top = chain.first else { return }
        for _ in chain where showing(top) {
            _ = key("escape", passed, pid)
            world.sleepMs(Self.pointGapMs)
        }
    }
}
