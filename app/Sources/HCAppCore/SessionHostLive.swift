/// F120 (contract § 0.3; ADR 0058), changed by ADR 0063 (human 2026-12-22: the app starts in Live): the Live half
/// of `SessionHost`, and its snapshot helpers.
///
/// A `LiveGrant` (the switch model's launch grant, or its gated click) is the session's standing grant: every
/// spawn while it is held is Live-capable, so a Stop, a crash, the retry or a back-off comes back Live. Only
/// `goRehearsal` (the switch), a `live_refused` tree (stop gesture or Accessibility missing) or Quit drops it.
/// Nothing here is stored.
extension SessionHost {
    /// The switch model's grant. With no tree (before the first spawn, or between trees) it is held for the next
    /// spawn. With a tree, only a ready Rehearsal tree, not stopping, is stopped (the next spawn is then Live).
    public func goLive(_ grant: LiveGrant) {
        guard !quitting, liveGrant == nil else { return }
        guard let tree, !tree.gone else {
            liveGrant = grant
            snapshot.liveRefused = nil
            snapshot.rehearsalChosen = false
            return
        }
        guard tree.ready, !tree.facts.liveCapable, !tree.stopIssued, snapshot.phase == .ready else { return }
        liveGrant = grant
        snapshot.liveRefused = nil
        snapshot.rehearsalChosen = false
        stopTree()
    }

    /// The switch while Live: drops the grant and stops a Live-capable tree (never gated: lowering).
    /// ADR 0063 amendment: it also marks the session as Rehearsal by choice, so a pause is never resumed.
    public func goRehearsal() {
        liveGrant = nil
        snapshot.rehearsalChosen = true
        guard let tree, !tree.gone, tree.facts.liveCapable else { return publish(phase: snapshot.phase) }
        stopTree()
    }

    /// At a tree's end: a `live_refused` tree keeps its reason for the switch and the menu, drops the grant and is
    /// never a crash (true: the caller starts a Rehearsal tree at once).
    func liveEnded(_ tree: Tree) -> Bool {
        guard tree.ended == .liveRefused else { return false }
        snapshot.liveRefused = tree.lastLiveBlock ?? .unavailable
        liveGrant = nil
        return true
    }

    // --- snapshot -----------------------------------------------------------------------------------------

    /// F154: the last load's value-free facts, shown from the next publish on.
    func record(_ facts: KeyFacts) {
        snapshot.routing = facts.routing
        snapshot.keyIssue = facts.issue
        snapshot.cloudSpeech = facts.cloudSpeech
    }

    func publish(phase: Phase) {
        snapshot.phase = phase
        snapshot.mode = ModeIndicator.mode(tree?.facts, confirmedGone: tree == nil)
        snapshot.secureTyping = secureTyping()
        snapshot.liveConfirmed = tree.map { !$0.gone && $0.facts.anyLiveReport } ?? false
        onChange(snapshot)
    }
}
