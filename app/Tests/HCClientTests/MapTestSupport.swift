import Foundation
import HCAccess

@testable import HCClient

struct MapNode: AXNodeHandle {
    let id: Int
}

func mn(_ id: Int) -> AXNode { AXNode(MapNode(id: id)) }

/// A fake app tree for the live map. Node 1 is the app, 2 its window, 3 the web area; tests add the rest.
final class FakeMapAX: MapAX, @unchecked Sendable {
    let lock = NSLock()
    var reads: [Int: MapRead] = [:]
    var values: [Int: String] = [:]
    var kids: [Int: [Int]] = [:]
    var parents: [Int: Int] = [:]
    var acts: [Int: [String]] = [:]
    /// pass A's answer (nil: search unsupported)
    var controls: [Int]? = []
    var anyType: [Int] = []
    var statics: [Int] = []
    var parentReads = 0
    var named: [String: [Int]] = [:]
    /// v1.29: the embedded frames' own web areas (AXFrameSearchKey)
    var frames: [Int] = []
    /// v1.27 pass B beyond: the nodes containing a text anywhere on the page (visibleOnly false)
    var beyond: [String: [Int]] = [:]
    var focusedID: Int?
    var hit: (Double, Double) -> Int? = { _, _ in nil }
    var progress: Double?
    var isBusy = false
    var awake = true
    var valueReads: [Int] = []
    var globalTimeout: Double?
    /// Called with the node id before each read (outside the lock): a test moves or changes things there.
    var readHook: (@Sendable (Int) -> Void)?

    init(areaFrame: AXRect = AXRect(x: 0, y: 100, width: 1200, height: 800)) {
        reads[2] = MapRead(
            role: "AXWindow", title: "Results", frame: AXRect(x: 0, y: 0, width: 1200, height: 900))
        reads[3] = MapRead(role: "AXWebArea", frame: areaFrame, url: "https://example.test/results")
        kids[2] = [3]
        parents[3] = 2
    }

    func add(
        _ id: Int, role: String, title: String? = nil, description: String? = nil, subrole: String? = nil,
        frame: AXRect? = nil, value: String? = nil, parent: Int = 3, actions: [String]? = nil,
        enabled: Bool = true, focused: Bool = false
    ) {
        lock.withLock {
            reads[id] = MapRead(
                role: role, subrole: subrole, title: title, description: description,
                frame: frame ?? AXRect(x: 100, y: Double(100 + 40 * id), width: 200, height: 30),
                enabled: enabled,
                focused: focused)
            if let value { values[id] = value }
            kids[parent, default: []].append(id)
            parents[id] = parent
            if let actions { acts[id] = actions }
        }
    }

    func setLabel(_ id: Int, _ title: String?) { lock.withLock { reads[id]?.title = title } }
    func setFrame(_ id: Int, _ f: AXRect) { lock.withLock { reads[id]?.frame = f } }
    func setValue(_ id: Int, _ v: String?) { lock.withLock { values[id] = v } }
    func setURL(_ v: String) { lock.withLock { reads[3]?.url = v } }
    func setFocus(_ id: Int?) { lock.withLock { focusedID = id } }
    func frame(_ id: Int) -> AXRect? { lock.withLock { reads[id]?.frame } }

    static func id(_ node: AXNode) -> Int { node.handle(as: MapNode.self)?.id ?? -1 }

    func setGlobalTimeout(_ seconds: Double) { lock.withLock { globalTimeout = seconds } }
    func application(pid: Int32) -> AXNode { mn(1) }
    func wake(_ app: AXNode) -> Bool { lock.withLock { awake } }
    func focusedWindow(_ app: AXNode) -> AXNode? { lock.withLock { reads[2] == nil ? nil : mn(2) } }
    func read(_ node: AXNode) -> MapRead {
        readHook?(Self.id(node))
        return lock.withLock { reads[Self.id(node)] ?? .gone }
    }
    func value(_ node: AXNode, max: Int) -> String? {
        lock.withLock {
            valueReads.append(Self.id(node))
            return values[Self.id(node)]
        }
    }
    func children(_ node: AXNode, max: Int) -> [AXNode]? {
        lock.withLock { kids[Self.id(node)].map { $0.prefix(max).map(mn) } }
    }
    func parent(_ node: AXNode) -> AXNode? {
        lock.withLock {
            parentReads += 1
            return parents[Self.id(node)].map(mn)
        }
    }
    func actions(_ node: AXNode) -> [String]? { lock.withLock { acts[Self.id(node)] } }
    func search(_ root: AXNode, keys: [MapSearchKey], text: String?, visibleOnly: Bool, limit: Int)
        -> [AXNode]?
    {
        lock.withLock {
            if let text, !visibleOnly { return (beyond[text] ?? []).prefix(limit).map(mn) }
            if let text { return (named[text] ?? []).map(mn) }
            if keys == [.frame] { return frames.map(mn) }
            if keys == [.anyType] { return anyType.map(mn) }
            if keys == [.staticText] { return statics.map(mn) }
            return controls.map { $0.prefix(limit).map(mn) }
        }
    }
    func focused(_ app: AXNode) -> AXNode? { lock.withLock { focusedID.map(mn) } }
    func elementAt(x: Double, y: Double) -> AXNode? { hit(x, y).map(mn) }
    func loadingProgress(_ area: AXNode) -> Double? { lock.withLock { progress } }
    /// v1.28: other attributes by node id and name (AXSelectedTextRange "0,5", AXHasPopup "1", ...)
    var attrs: [Int: [String: String]] = [:]
    func setAttr(_ id: Int, _ name: String, _ v: String?) {
        lock.withLock { attrs[id, default: [:]][name] = v }
    }
    func attribute(_ node: AXNode, _ name: String, max: Int) -> String? {
        lock.withLock { attrs[Self.id(node)]?[name] }
    }
    func busy(_ area: AXNode) -> Bool { lock.withLock { isBusy } }
    /// v1.29 native: the menu bar's node id, array counts and element-array attributes by node id and name
    var menuBarID: Int?
    var counts: [Int: [String: Int]] = [:]
    var lists: [Int: [String: [Int]]] = [:]
    func menuBar(_ app: AXNode) -> AXNode? { lock.withLock { menuBarID.map(mn) } }
    func count(_ node: AXNode, _ name: String) -> Int? { lock.withLock { counts[Self.id(node)]?[name] } }
    func nodes(_ node: AXNode, _ name: String, max: Int) -> [AXNode]? {
        lock.withLock { lists[Self.id(node)]?[name].map { $0.prefix(max).map(mn) } }
    }
    /// v1.29 native: no web area; the window (node 2) holds the tests' controls
    func goNative() {
        lock.withLock {
            reads[3] = nil
            kids[2] = []
        }
    }
}

/// A clock the reader's waits advance.
final class MapClock: @unchecked Sendable {
    private let lock = NSLock()
    private var ms = 0
    var now: Int { lock.withLock { ms } }
    func sleep(_ d: Int) { lock.withLock { ms += d } }
}

func mapReader(_ ax: FakeMapAX, _ clock: MapClock = MapClock()) -> MapReader {
    MapReader(ax: ax, sleepMs: { clock.sleep($0) }, nowMs: { clock.now })
}
