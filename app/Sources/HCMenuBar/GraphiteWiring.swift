import AppKit
import HCAppCore
import HCAppUI

/// Graphite (human 2026-12-22): joins the step feed (HCAppCore) to the floating column (HCAppUI) and gives the
/// status item its Tile state. It only reads: the task bar's sends, the host's task events, push-to-talk's mic
/// state and transcript, and whether a card is up. Its one control is Stop, the menu's own Stop route; "Try
/// again" only reopens the task bar with the last task filled in (nothing is sent until the user submits).
@MainActor
final class GraphiteWiring {
    let feed: StepFeed
    let renderer: StepPanelRenderer
    private let bar: TaskBarWiring
    private let host: SessionHost
    private var snapshot = SessionHost.Snapshot.initial
    private var targetPID: pid_t?
    private var lastBoard: StepBoard?
    private var lastTile: TileState = .idle
    private var timer: Timer?
    private var avoidCache: (at: Double, frame: CGRect?)?
    /// The push-to-talk key's caps (from the menu's preset title) and the status item's refresh.
    var keys: () -> [String] = { ["⌃", "⌥", "V"] }
    var tileChanged: () -> Void = {}

    init(bar: TaskBarWiring, host: SessionHost) {
        self.bar = bar
        self.host = host
        let workspace = bar.workspace
        feed = StepFeed(names: { id in workspace.running().first { $0.bundleID == id }?.name })
        renderer = StepPanelRenderer(actions: StepPanelActions(stop: {}))
        renderer.actions = StepPanelActions(
            stop: { [weak self] in self?.stopPressed() }, retry: { [weak self] in self?.retry() })
        renderer.avoid = { [weak self] in self?.avoid() }
        bar.driver.onSent = { [weak self] message in self?.sent(message) }
        timer = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.refresh() }
        }
    }

    var now: Double { ProcessInfo.processInfo.systemUptime }

    func snapshot(_ snapshot: SessionHost.Snapshot) {
        self.snapshot = snapshot
        refresh()
    }

    func task(_ event: TaskEvent) {
        feed.task(event, mode: snapshot.mode, now: now)
        refresh()
    }

    /// The tile the status item shows now.
    var tile: TileState {
        TileState.of(
            phase: snapshot.phase, mic: bar.model.voice, cardUp: bar.model.cardUp(), feed: feed, now: now)
    }

    func refresh() {
        let caps = keys()
        let tile = tile
        if tile != lastTile {
            lastTile = tile
            tileChanged()
        }
        let board = StepBoard(
            feed: feed, agent: snapshot.agentName, tile: tile,
            caption: Caption(
                mic: bar.model.voice, heard: bar.model.heard, hint: bar.model.voiceHint, now: now,
                key: caps.joined(), since: bar.model.voiceSince, cloud: bar.model.voiceCloud),
            now: now)
        guard board != lastBoard else { return }
        lastBoard = board
        renderer.render(board, keys: caps)
    }

    func quit() {
        timer?.invalidate()
        renderer.hide()
    }

    private func sent(_ message: AppChannelCodec.AppMessage) {
        guard let (id, text, app) = AppChannelCodec.taskFields(message), bar.model.pending?.id == id else {
            return  // task stream: a follow-up joins the running task's panel
        }
        let target = bar.model.target.flatMap { $0.bundleID == app ? $0 : nil }
        targetPID = target?.pid
        avoidCache = nil
        feed.started(id: id, text: text, appName: target?.name, appBundle: app)
        refresh()
    }

    private func stopPressed() {
        host.stop()  // the menu's Stop: writes the stop byte first
        feed.stopped(now: now)
        refresh()
    }

    private func retry() {
        feed.dismiss()
        bar.openFromMenu(captured: bar.workspace.frontmost())
        bar.model.chooseHistory(0)
        bar.render()
        refresh()
    }

    /// The target's front window (read at most once a second; bounds need no permission).
    private func avoid() -> CGRect? {
        if let cache = avoidCache, now - cache.at < 1 { return cache.frame }
        let frame = targetPID.flatMap(WindowFrames.front(pid:))
        avoidCache = (now, frame)
        return frame
    }
}

/// The front on-screen window of a process, from the window server's list (bounds only, never names or
/// pixels), in AppKit coordinates.
enum WindowFrames {
    static func front(pid: pid_t) -> CGRect? {
        let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
        guard let list = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else {
            return nil
        }
        for info in list {
            guard (info[kCGWindowOwnerPID as String] as? Int).map(pid_t.init) == pid,
                (info[kCGWindowLayer as String] as? Int) == 0,
                let bounds = info[kCGWindowBounds as String] as? NSDictionary,
                let rect = CGRect(dictionaryRepresentation: bounds as CFDictionary)
            else { continue }
            return PanelPlacement.appKit(rect, primaryHeight: NSScreen.screens.first?.frame.height ?? 0)
        }
        return nil
    }
}
