/// F120 (contract § 0.3; ADR 0057): the Live half of `SessionHost`, and its snapshot helpers.
///
/// A `LiveGrant` (the switch's gated click) makes only the next spawn Live-capable: `goLive` stops a ready
/// Rehearsal tree and `keysLoaded` consumes the grant. Every Stop, Quit, retry, crash, back-off or missing brain
/// clears a pending grant, and a Live tree's end never leaves one, so whatever ends Live, the next tree is
/// Rehearsal. Nothing here is stored.
extension SessionHost {
    /// The switch's gated click. Only a ready Rehearsal tree, not stopping, not quitting and with no other grant
    /// pending, is stopped; the next spawn is then Live-capable (the grant is consumed there).
    public func goLive(_ grant: LiveGrant) {
        guard let tree, !tree.gone, tree.ready, !tree.facts.liveCapable, !tree.stopIssued, !quitting,
            pendingGrant == nil, snapshot.phase == .ready
        else { return }
        pendingGrant = grant
        snapshot.liveRefused = nil
        stopTree()
    }

    /// At a tree's end: a `live_refused` tree keeps its reason for the switch and is never a crash (true: the
    /// caller starts a Rehearsal tree at once); a Live tree's end clears any grant (never a second period).
    func liveEnded(_ tree: Tree) -> Bool {
        if tree.ended == .liveRefused {
            snapshot.liveRefused = tree.lastLiveBlock ?? .unavailable
            pendingGrant = nil
            return true
        }
        if tree.facts.liveCapable { pendingGrant = nil }
        return false
    }

    // --- snapshot -----------------------------------------------------------------------------------------

    /// F154: the last load's value-free facts, shown from the next publish on.
    func record(_ facts: KeyFacts) {
        snapshot.routing = facts.routing
        snapshot.keyIssue = facts.issue
    }

    func publish(phase: Phase) {
        snapshot.phase = phase
        snapshot.mode = ModeIndicator.mode(tree?.facts, confirmedGone: tree == nil)
        onChange(snapshot)
    }
}
