import Foundation

/// Depth-first, visible-first accessibility walk of one app's windows into rows (plan.md section 4.1,
/// contracts F022 and F023).
///
/// Bounds (F023): every element gets a `limits.callTimeout` (0.15 s) messaging timeout before its first
/// read; the whole walk has a `limits.budget` (250 ms) checked on `clock` before every backend call (the
/// set-timeout calls, the window count and the window list included); the first timed-out call stops the
/// walk. Every backend call is exactly one IPC call to the app (a frame is two calls, `position` then
/// `size`; a list is two calls, count then copy), so each IPC call has its own budget check. Only the one
/// call that starts just before the deadline can still run, for at most one timeout, so the **worst case is
/// ≤ budget + one call (≤ 250 + 150 ms)**. On any stop the rows built so far are returned with `truncated`
/// and a `reason`;
/// a row whose reads were cut short is dropped, never emitted half-read.
/// Tables, outlines, lists and grids contribute only their visible rows (`VisibleChildren.swift`).
/// Stop (F034): `isCancelled` is checked at the same points as the budget, before every backend call; once
/// it says true the walk stops with `cancelled` set and reads nothing more.
/// Focus (fix-focus-flag): the app's focused UI element is read once, before the windows, and only the row
/// whose element is equal to it (`CFEqual`) is flagged `focused`; no element's own `AXFocused` is read.
/// Priority under the row cap (chrome-task; web-act: per window): an `AXWebArea` below a window gets its own
/// row in place, but its children are walked only after that window's native parts, in the order the web
/// areas were found, with the context they would have had (paths, fingerprints and facts unchanged; only the
/// order moves). Windows go in the app's order (frontmost first), each one whole before the next, so the
/// front window's content is never cut for a background window's toolbar. A
/// web area inside an unlabelled row or cell still waiting for its child text is walked in place. While the
/// focused element has no row, other rows fill at most `maxRows - 1`; past that the walk (still bounded)
/// emits only the focused row, then stops.
public enum Walker {
    /// `clock` is monotonic: `ContinuousClock` in production, a fake in tests.
    public static func walk(
        pid: pid_t, backend: some AXBackend, limits: WalkLimits = WalkLimits(),
        clock: some Clock<Duration> = ContinuousClock(), isCancelled: @escaping () -> Bool = { false }
    ) -> WalkResult {
        var session = WalkSession(backend: backend, limits: limits, clock: clock, isCancelled: isCancelled)
        let app = backend.application(pid: pid)
        if session.enter(app), session.readAppFocus(app), let windows = session.windows(of: app) {
            var siblings = SiblingContext(parentLabel: nil)
            for window in windows where !session.stopped {
                session.beginWindow()
                session.visit(window, depth: 0, context: &siblings, viewport: nil)
                session.endWindowPart()
                session.walkDeferredWeb()
            }
        }
        session.sealWindowDefaultButtons()
        return session.finish()
    }
}

/// What preceding siblings and the parent offer as `near` text for an unlabelled element.
/// It also carries the F025 identity state of one level (`WalkIdentity.swift`).
struct SiblingContext {
    let parentLabel: String?
    var precedingText: String?
    /// The parent's AX path (empty under a window), the root window's origin and title.
    let parentPath: [AXPathStep]
    let windowOrigin: WalkPoint?
    let windowTitle: String?
    /// The parent's nearest modal container (F137); a root's own is decided from its subrole.
    let container: WalkContainer
    /// F186: whether the parent is under (or is) a web area; nil when that couldn't be verified.
    let inWeb: Bool?
    /// F186 Rev 3: the root window's default-button fact, inherited by every row in that window.
    let windowDefaultButton: Bool?
    /// return-smart: whether the parent is under (or is) a search landmark / a toolbar; nil: unverified.
    var inSearch: Bool? = false
    var inToolbar: Bool? = false
    /// Siblings iterated so far at this level, by normalized role (`?` when unknown).
    var siblingRoles = AXPathCounter()

    init(
        parentLabel: String?, parentPath: [AXPathStep] = [], windowOrigin: WalkPoint? = nil,
        windowTitle: String? = nil, container: WalkContainer = .dialog, inWeb: Bool? = false,
        windowDefaultButton: Bool? = nil
    ) {
        self.container = container
        self.inWeb = inWeb
        self.windowDefaultButton = windowDefaultButton
        self.parentLabel = parentLabel
        self.parentPath = parentPath
        self.windowOrigin = windowOrigin
        self.windowTitle = windowTitle
    }

    var near: String? { precedingText ?? parentLabel }
}

/// The raw role and subrole reads of one node (nil subrole: the read threw), handed to `SecureGuard`.
/// A role or subrole string longer than `WalkNormalize.roleCap` scalars or UTF-16 units is not a real role
/// and may have been cut, hiding a secure role behind padding, so it counts as unverifiable: secure, fail
/// closed (F023 security review and re-check).
struct RoleProbe {
    let role: AXAttrValue
    let subrole: AXAttrValue?

    var roleUnverified: Bool { WalkNormalize.mayBeCut(role) }
    var subroleUnverified: Bool { subrole.map(WalkNormalize.mayBeCut) ?? true }
}

/// Mutable state of one walk. Recursion depth is bounded by `limits.maxDepth`.
struct WalkSession<Backend: AXBackend, WalkClock: Clock<Duration>> {
    let backend: Backend
    let limits: WalkLimits
    let clock: WalkClock
    let start: WalkClock.Instant
    let deadline: WalkClock.Instant
    var result = WalkResult()
    var visits = 0
    var visited = Set<AXNode>()
    var stopped = false
    /// The app's focused UI element, read once per walk before any window; the only node flagged `focused`.
    var appFocused: AXNode?
    /// F186 Rev 4, one entry per root window walked. A window holding a SwiftUI hosting view
    /// (`AXHostingView`), whose `.defaultAction` shortcut doesn't show up as `AXDefaultButton` (probed), has
    /// an unknown default-button fact. `rowWindows[i]` is the window of `result.rows[i]`.
    var windowFacts: [WindowFacts] = []
    var rowWindows: [Int] = []
    /// The window being walked: the last one appended, or a deferred web area's in the deferred pass.
    var windowIndex: Int?
    /// Web areas of the current window waiting for its deferred pass; `deferring` is false while it runs.
    var deferred: [DeferredWeb] = []
    var deferring = true
    /// Emitted unlabelled rows or cells being walked that still wait for their child text.
    var childTextPending = 0
    /// The focused element's row is out; `focusOnly`: the cap left room for that row alone.
    var focusEmitted = false
    var focusOnly = false
    let isCancelled: () -> Bool

    init(
        backend: Backend, limits: WalkLimits, clock: WalkClock, isCancelled: @escaping () -> Bool = { false }
    ) {
        self.isCancelled = isCancelled
        self.backend = backend
        self.limits = limits
        self.clock = clock
        start = clock.now
        deadline = start.advanced(by: limits.budget)
    }

    /// Visits one node and its subtree, then records the text it offers to later siblings. `viewport` is
    /// the nearest enclosing scroll area's (else the window's) frame, passed down, never re-read. Every
    /// child iterated counts toward its level's path indexes, under `?` until its role is known (F025).
    mutating func visit(_ node: AXNode, depth: Int, context: inout SiblingContext, viewport: WalkFrame?) {
        var pathRole: String?
        defer { if depth > 0 { context.countSibling(pathRole) } }
        guard !stopped, countVisit() else { return }
        guard depth < limits.maxDepth else { return truncate(.cap) }
        guard visited.insert(node).inserted, enter(node) else { return }

        // Role and subrole are both read before anything else. A secure role or subrole (any case or
        // padding), either read failing, or a role that is missing or not a string seals the subtree:
        // a secure field's children may hold its text (F024, SecureGuard).
        guard let role = read(node, .role, maxScalars: WalkNormalize.roleCap) else {
            // Role failed: the node might be a secure field, so skip the row and seal the subtree
            // (security carve-out to contract Rev 2 item 3, which walked it). Fail closed.
            sealChildren(of: node)
            return
        }
        let probe = RoleProbe(role: role, subrole: read(node, .subrole, maxScalars: WalkNormalize.roleCap))
        if case .string(AXRoles.hostingView)? = probe.subrole, let windowIndex {
            windowFacts[windowIndex].hosting = true
        }
        let secure = SecureGuard.treatAsSecure(
            role: probe.role, subrole: probe.subrole, roleError: probe.roleUnverified,
            subroleError: probe.subroleUnverified)
        let rawRole: String? = if case .string(let text) = role { text } else { nil }
        let roleName = rawRole.map(AXRoles.normalized)
        pathRole = roleName
        let path = context.path(for: roleName, depth: depth)
        let label = resolveLabel(node)
        let windowTitle = depth == 0 ? label : context.windowTitle
        let container = AXRoles.container(
            role: rawRole, subrole: probe.subrole, depth: depth, inherited: context.container)
        let inWeb = AXRoles.inWeb(rawRole: rawRole, inherited: depth == 0 ? false : context.inWeb)
        let inSearch = AXRoles.inSearch(
            rawRole: rawRole, subrole: probe.subrole, inherited: depth == 0 ? false : context.inSearch)
        let inToolbar = AXRoles.inToolbar(rawRole: rawRole, inherited: depth == 0 ? false : context.inToolbar)
        let windowDefaultButton =
            depth == 0 ? AXRoles.defaultButton(read(node, .defaultButton)) : context.windowDefaultButton
        guard !stopped else { return }
        var ownFrame: WalkFrame??
        var rowIndex: Int?
        let wantsRow = roleName.map { !(AXRoles.structural.contains($0) && label == nil) } ?? false
        if let roleName, wantsRow, !mayEmitRow(node) {
            guard !stopped else { return }
            let offered = offeredText(
                unemitted: node, role: roleName, probe: probe, label: label, secure: secure)
            if let offered { context.precedingText = offered }
        } else if let roleName, wantsRow {
            var (row, frame) = makeRow(
                node, role: roleName, probe: probe, label: label, secure: secure, near: context.near)
            row.container = container
            row.subrole = AXRoles.wireSubrole(probe.subrole)
            row.inWeb = inWeb
            row.windowDefaultButton = windowDefaultButton
            row.inSearch = inSearch
            row.inToolbar = inToolbar
            row.autocomplete = readAutocomplete(node, role: roleName, secure: secure)
            guard !stopped else { return }
            row.identify(
                path: path, frame: frame, windowOrigin: depth == 0 ? frame?.origin : context.windowOrigin,
                windowTitle: windowTitle)
            rowIndex = result.rows.count
            result.rows.append(row)
            result.nodes.append(node)
            rowWindows.append(windowIndex ?? -1)
            ownFrame = .some(frame)
            if let offered = offeredText(row) { context.precedingText = offered }
            if row.flags.contains(.focused) {
                focusEmitted = true
                if focusOnly { truncate(.cap, stop: true) }
            }
        }
        guard !stopped else { return }
        if secure {
            sealChildren(of: node)
        } else {
            let inner = innerViewport(node, role: roleName, depth: depth, known: ownFrame, outer: viewport)
            var siblings = SiblingContext(
                parentLabel: label, parentPath: path,
                windowOrigin: depth == 0 ? inner?.origin : context.windowOrigin, windowTitle: windowTitle,
                container: container, inWeb: inWeb, windowDefaultButton: windowDefaultButton)
            siblings.inSearch = inSearch
            siblings.inToolbar = inToolbar
            if deferring, depth > 0, rawRole == AXRoles.webArea, childTextPending == 0, let windowIndex {
                deferred.append(
                    DeferredWeb(
                        node: node, depth: depth, viewport: inner, siblings: siblings, rowIndex: rowIndex,
                        window: windowIndex))
                return
            }
            let waits = rowIndex.map { awaitsChildText(result.rows[$0]) } ?? false
            if waits { childTextPending += 1 }
            walkChildren(of: node, role: roleName, depth: depth, viewport: inner, siblings: &siblings)
            if waits { childTextPending -= 1 }
            if let rowIndex { gatherChildText(forRowAt: rowIndex) }
        }
    }

    /// Counts a secure node's direct children without visiting them (no attribute of theirs is read).
    private mutating func sealChildren(of node: AXNode) {
        guard let children = count(node, .children) else { return }
        result.secureChildrenSkipped += max(children, 0)
    }

    mutating func walkChildren(
        of node: AXNode, role: String?, depth: Int, viewport: WalkFrame?, siblings: inout SiblingContext
    ) {
        guard let children = childrenToWalk(of: node, role: role, viewport: viewport) else { return }
        for child in children where !stopped {
            visit(child, depth: depth + 1, context: &siblings, viewport: viewport)
        }
    }

    /// One attribute read, budgeted and bounded to `WalkNormalize.textCap` scalars. A thrown failure
    /// counts an error and yields nil; a timeout also stops the walk.
    mutating func read(_ node: AXNode, _ attr: AXAttr, maxScalars: Int = WalkNormalize.textCap)
        -> AXAttrValue?
    {
        let backend = self.backend
        return call { try backend.attribute(node, attr, maxScalars: maxScalars) }
    }

    /// title > description > help, first non-empty after trimming.
    private mutating func resolveLabel(_ node: AXNode) -> String? {
        for attr in [AXAttr.title, .description, .help] {
            if let value = read(node, attr), let label = WalkNormalize.label(value) {
                return label
            }
        }
        return nil
    }

    /// Builds the row and returns its frame (nil when unreadable). `secure` was decided from role and
    /// subrole before this; it fails closed. The value is requested only here, behind
    /// `SecureGuard.mayRequestValue` (F024).
    private mutating func makeRow(
        _ node: AXNode, role: String, probe: RoleProbe, label: String?, secure: Bool, near: String?
    ) -> (WalkRow, WalkFrame?) {
        var row = WalkRow(role: role, label: label, secure: secure)
        row.value = readValue(node, role: role, probe: probe, secure: secure)
        if label == nil, AXRoles.wantsNear(role, secure: secure) {
            row.near = near
        }
        let frame = readFrame(node)
        row.frame = frame ?? .zero
        row.flags = readFlags(node, role: role, secure: secure)
        return (row, frame)
    }

    /// The value, requested only behind `SecureGuard.mayRequestValue` (F024).
    private mutating func readValue(_ node: AXNode, role: String, probe: RoleProbe, secure: Bool) -> String? {
        guard
            SecureGuard.mayRequestValue(
                role: probe.role, subrole: probe.subrole, roleError: probe.roleUnverified,
                subroleError: probe.subroleUnverified),
            !secure, AXRoles.carriesValue.contains(role), let value = read(node, .value)
        else { return nil }
        return WalkNormalize.value(value, role: role)
    }

    /// The clamped frame, or nil when missing, failed or not finite (not finite counts an error). Position
    /// and size are two reads, each behind its own budget check; size is not read without a position.
    mutating func readFrame(_ node: AXNode) -> WalkFrame? {
        guard case .point(let x, let y)? = read(node, .position),
            case .size(let width, let height)? = read(node, .size)
        else { return nil }
        guard let frame = WalkNormalize.frame(AXRect(x: x, y: y, width: width, height: height)) else {
            result.errors += 1
            return nil
        }
        return frame
    }

    private mutating func readFlags(_ node: AXNode, role: String, secure: Bool) -> [WalkFlag] {
        var flags: [WalkFlag] = []
        for flag in WalkFlag.allCases {
            switch flag {
            case .enabled: if read(node, .enabled) == .bool(true) { flags.append(flag) }
            case .focused: if let appFocused, node == appFocused { flags.append(flag) }
            case .selected: if read(node, .selected) == .bool(true) { flags.append(flag) }
            case .expanded: if read(node, .expanded) == .bool(true) { flags.append(flag) }
            case .editable:
                if !secure, AXRoles.text.contains(role), settable(node, .value) { flags.append(flag) }
            }
        }
        return flags
    }

    /// fix-focus-flag: one budgeted call on the app element. An element's own `AXFocused` can be true on
    /// many elements at once (FixtureApp's outline cells), so the flag follows the app's focused UI element,
    /// compared by element identity (`CFEqual`). None, unsupported or a failed read flags nothing (the brain
    /// then treats focus as unknown); false only when the walk stopped.
    mutating func readAppFocus(_ app: AXNode) -> Bool {
        let backend = self.backend
        appFocused = call { try backend.focusedElement(of: app) } ?? nil
        return !stopped
    }

    private mutating func settable(_ node: AXNode, _ attr: AXAttr) -> Bool {
        let backend = self.backend
        return call { try backend.isSettable(node, attr) } ?? false
    }

    /// The text a node left without a row (focus-only walk) would offer, so the focused row's `near` is the
    /// same as in an uncut walk. Only a static text's value is read.
    private mutating func offeredText(
        unemitted node: AXNode, role: String, probe: RoleProbe, label: String?, secure: Bool
    ) -> String? {
        var row = WalkRow(role: role, label: label, secure: secure)
        if role == AXRoles.staticText {
            row.value = readValue(node, role: role, probe: probe, secure: secure)
        }
        return offeredText(row)
    }

    /// Text a row offers as `near` to later siblings: static text value or label, or a labelled group's label.
    private func offeredText(_ row: WalkRow) -> String? {
        if row.secure { return nil }
        if row.role == AXRoles.staticText {
            return row.value.flatMap { WalkNormalize.label(.string($0)) } ?? row.label
        }
        return AXRoles.structural.contains(row.role) ? row.label : nil
    }
}
