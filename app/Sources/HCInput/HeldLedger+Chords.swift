/// fix-actions (launch test 2026-12-26): a chord modifier that lost its key-up. A system chord (⌘Space, ⌃←,
/// ⌃→) is posted whole at the HID tap, so nothing stays in the ledger; if its modifier's up never landed the
/// system reads that modifier as held. When the hands check finds a modifier down with no user input for
/// `Hands.stuckAfterMs`, it asks here: only a modifier this ledger has chorded gets one marked key-up at the
/// HID tap (never a key the user may hold for their own reasons), and never after a stop.
extension HeldLedger {
    /// One whole system chord (⌘Space, ⌃←, ⌃→; ADR 0076) at the HID tap, nothing recorded (down and up in one sink
    /// call); refused after a stop or with a modifier stuck on `pid`, like a down. Its modifier is remembered.
    public func chord(_ chord: SystemChord, pid: Int32) -> PostResult {
        whole(pid) {
            chorded.insert(chord.modifier)
            try sink.postChord(chord)
        }
    }

    /// One marked key-up for `keycode` when it is the left-side code of a modifier this ledger chorded;
    /// `.invalid` for any other key (nothing posted).
    @discardableResult
    public func releaseChordModifier(_ keycode: UInt16) -> PostResult {
        lock.withLock {
            guard let modifier = chorded.first(where: { $0.keycode == keycode }) else { return .invalid }
            guard !isSealed, !isStopped() else { return .sealed }
            return (try? sink.postModifierUp(modifier)) != nil ? .posted : .failed
        }
    }
}
