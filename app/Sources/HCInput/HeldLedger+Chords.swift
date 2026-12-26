/// fix-actions (launch test 2026-12-26): a chord modifier that lost its key-up. A system chord (⌘Space, ⌃←,
/// ⌃→) is posted whole at the HID tap, so nothing stays in the ledger; if its modifier's up never landed the
/// system reads that modifier as held. The hands check asks here only for a modifier whose last down was our own
/// marked event (Hands): only a modifier this ledger has chorded gets one marked key-up at the HID tap, once
/// (it leaves `chorded`), and never after a stop.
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
            guard (try? sink.postModifierUp(modifier)) != nil else { return .failed }
            chorded.remove(modifier)  // released once: a later press of it is never ours again
            return .posted
        }
    }

    /// Whether `keycode` is the left-side code of a modifier this ledger chorded (and hasn't released since).
    public func hasChorded(_ keycode: UInt16) -> Bool {
        lock.withLock { chorded.contains { $0.keycode == keycode } }
    }
}
