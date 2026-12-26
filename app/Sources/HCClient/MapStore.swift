import Dispatch
import Foundation
import HCAccess

/// Live map store (docs/engine/plan.md § 3 "Map", § 10.1-10.2): per target app one serial queue for every
/// accessibility call, the current map and the last few versions (an action names the version it was judged
/// on). Refresh without capture (§ 10.2 fallback): while a task is working on the app, pass A every 200 ms;
/// a changed controls fingerprint rebuilds the map (same passes) and bumps its version. SCStream-driven
/// refresh is left for later (no recording indicator this way). A refresh that finds the app's window private
/// drops its maps and stops (seam review M(b)).
public final class MapStore: @unchecked Sendable {
    public static let refreshMs = 200
    /// The refresh keeps running this long after the last map request or map action for the app.
    public static let watchMs = 15_000
    static let keep = 4
    static let timeout = 0.25

    let reader: MapReader
    let nowMs: @Sendable () -> Int
    private let lock = NSLock()
    private var queues: [Int32: DispatchQueue] = [:]
    private var history: [Int32: [MapSnapshot]] = [:]
    private var watchUntil: [Int32: Int] = [:]
    private var polling: Set<Int32> = []
    /// Tests turn the timer off and call `refresh` themselves.
    let schedules: Bool
    /// v1.29: whether the app shows web content as its page (a Chromium browser, an Electron app): its window
    /// waits for the web area; any other app without a page-sized web area is mapped natively at once.
    let webHost: @Sendable (Int32) -> Bool
    /// Seam review M(b): whether the app's front window is a private browsing window (`CuWorld.privateWindow`).
    /// A background refresh never reads one: it drops the app's map and stops watching.
    let privateWindow: @Sendable (Int32) -> Bool

    public init(
        reader: MapReader, nowMs: @escaping @Sendable () -> Int, schedules: Bool = true,
        webHost: @escaping @Sendable (Int32) -> Bool = { _ in true },
        privateWindow: @escaping @Sendable (Int32) -> Bool = { _ in false }
    ) {
        self.reader = reader
        self.nowMs = nowMs
        self.schedules = schedules
        self.webHost = webHost
        self.privateWindow = privateWindow
        reader.ax.setGlobalTimeout(Self.timeout)
    }

    /// The app's own serial queue (created once; never the main thread).
    public func queue(_ pid: Int32) -> DispatchQueue {
        lock.withLock {
            if let q = queues[pid] { return q }
            let q = DispatchQueue(label: "housefly.map.\(pid)", qos: .userInitiated)
            queues[pid] = q
            return q
        }
    }

    public func current(_ pid: Int32) -> MapSnapshot? { lock.withLock { history[pid]?.last } }

    /// Version `version` of the app's map, if it is still kept.
    public func snapshot(_ pid: Int32, version: Int) -> MapSnapshot? {
        lock.withLock { history[pid]?.last { $0.version == version } }
    }

    /// The element `id` of version `version`, if that version is still kept.
    public func element(_ pid: Int32, version: Int, id: Int) -> MapElement? {
        lock.withLock { history[pid]?.last { $0.version == version }?.element(id) }
    }

    /// Builds the map now. Call on `queue(pid)`. A busy app keeps the old map, marked stale.
    @discardableResult
    public func build(
        pid: Int32, text: String?, boxes: Bool, lists: Bool = false, beyond: Bool = false,
        menus: Bool = false,
        extra: MapExtra = MapExtra()
    ) -> MapSnapshot? {
        let previous = current(pid)
        switch reader.build(
            pid: pid, text: text, boxes: boxes, lists: lists, beyond: beyond, previous: previous,
            menus: menus,
            expectWeb: webHost(pid), extra: extra)
        {
        case .map(var snap):
            snap.builtAtMs = nowMs()
            (snap.plain, snap.also) = (extra.plain, extra.also)  // v1.29: a refresh repeats them
            record(snap)
            return snap
        case .busy:
            guard var old = previous else { return nil }
            old.stale = true
            lock.withLock {
                if var list = history[pid], !list.isEmpty {
                    list[list.count - 1] = old
                    history[pid] = list
                }
            }
            return old
        }
    }

    private func record(_ snap: MapSnapshot) {
        lock.withLock {
            var list = history[snap.pid] ?? []
            if let last = list.last, last.version == snap.version {
                list[list.count - 1] = snap
            } else {
                list.append(snap)
            }
            history[snap.pid] = Array(list.suffix(Self.keep))
        }
    }

    /// Keep the refresh running for `pid` (a map request or a map action just happened).
    public func watch(_ pid: Int32) {
        let start = lock.withLock { () -> Bool in
            watchUntil[pid] = nowMs() + Self.watchMs
            return polling.insert(pid).inserted
        }
        if start, schedules { schedule(pid) }
    }

    /// Whether the refresh is running for `pid`.
    public func watching(_ pid: Int32) -> Bool {
        lock.withLock { polling.contains(pid) && nowMs() < watchUntil[pid] ?? 0 }
    }

    /// Seam review M(b): the app's maps are dropped and its refresh stops (a private window came forward).
    func forget(_ pid: Int32) {
        lock.withLock {
            history[pid] = nil
            watchUntil[pid] = nil
            polling.remove(pid)
        }
    }

    private func schedule(_ pid: Int32) {
        queue(pid).asyncAfter(deadline: .now() + .milliseconds(Self.refreshMs)) { [weak self] in
            guard let self else { return }
            let alive = self.lock.withLock { () -> Bool in
                if self.nowMs() < self.watchUntil[pid] ?? 0 { return true }
                self.polling.remove(pid)
                return false
            }
            guard alive else { return }
            self.refresh(pid)
            self.schedule(pid)
        }
    }

    /// One refresh tick (on `queue(pid)`): pass A; a changed controls fingerprint rebuilds the map.
    /// Returns whether the version changed.
    @discardableResult
    public func refresh(_ pid: Int32) -> Bool {
        guard let snap = current(pid) else { return false }
        if privateWindow(pid) {
            forget(pid)
            return false
        }
        guard snap.readiness == .ready else {
            return build(
                pid: pid, text: snap.text, boxes: snap.boxes, lists: snap.lists, beyond: snap.beyond,
                menus: snap.menus, extra: snap.extra)?.version != snap.version
        }
        guard let now = reader.controlsFingerprint(snap) else { return false }
        if now == snap.controlsFingerprint { return false }
        return build(
            pid: pid, text: snap.text, boxes: snap.boxes, lists: snap.lists, beyond: snap.beyond,
            menus: snap.menus, extra: snap.extra)?.version != snap.version
    }
}
