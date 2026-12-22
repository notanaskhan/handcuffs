import Foundation
import HCAccess
import HCClient
import HCInput
import HCInputTestSupport
import HCProtocol
import HCStop
import Testing

/// F049: an element handle for the act tests (synthetic; no AX).
struct TestNode: AXNodeHandle {
    let id: Int
}

func node(_ id: Int) -> AXNode { AXNode(TestNode(id: id)) }

/// A layout table: `a`–`z` and `0`–`9` at the ANSI positions, optionally with keys swapped (AZERTY a↔q).
enum TestLayouts {
    static let ansi: [UInt16: String] = [
        0: "a", 11: "b", 8: "c", 2: "d", 14: "e", 3: "f", 5: "g", 4: "h", 34: "i", 38: "j", 40: "k", 37: "l",
        46: "m", 45: "n", 31: "o", 35: "p", 12: "q", 15: "r", 1: "s", 17: "t", 32: "u", 9: "v", 13: "w",
        7: "x", 16: "y", 6: "z", 29: "0", 18: "1", 19: "2", 20: "3", 21: "4", 23: "5", 22: "6", 26: "7",
        28: "8", 25: "9",
    ]

    /// AZERTY's a/q and z/w swap: the physical ANSI `q` key (12) types `a`.
    static var azerty: [UInt16: String] {
        var table = ansi
        table[0] = "q"
        table[12] = "a"
        table[6] = "w"
        table[13] = "z"
        return table
    }
}

final class FakeLayout: KeyLayoutSource, @unchecked Sendable {
    private let lock = NSLock()
    private var plain: [UInt16: String]?
    private var held: [UInt16: String]?
    private(set) var reads = 0
    /// F064: runs on every table read, outside the lock (e.g. to stop mid-lookup).
    var onRead: (@Sendable () -> Void)?

    init(plain: [UInt16: String]? = TestLayouts.ansi, withModifiers: [UInt16: String]? = nil) {
        self.plain = plain
        self.held = withModifiers
    }

    func table(modifiers: Set<Modifier>) -> [UInt16: String]? {
        onRead?()
        return lock.withLock {
            reads += 1
            return modifiers.isEmpty ? plain : (held ?? plain)
        }
    }

    /// The user switches the keyboard layout (security LOW 8: the executor re-reads it before the first down).
    func switchTo(_ table: [UInt16: String]) {
        lock.withLock {
            plain = table
            held = nil
        }
    }
}

/// Every OS fact the ladder and the executor read, mutable from a test, plus hooks that run inside a read.
final class FakeWorld: @unchecked Sendable {
    let lock = NSLock()
    var now: Int64 = 1_000_000_000
    var ticketOK = true
    /// F185: when set, the ticket check runs this (e.g. a real `TicketVerifier`) instead of `ticketOK`.
    var verifyOverride: (@Sendable (HCMessage) -> RefusalReason?)?
    var bringForwardBusy = false
    var privacy: PrivateLatch.State = .off
    var ownPIDs: Set<Int32> = []
    var ownBundles: Set<String> = []
    /// The launch signature check ran past its 500 ms budget (W2).
    var trustTimesOut = false
    var frontmost: Int32? = 100
    /// F179's `PreActReach` answer (window-server stage evidence, verified pid and launch date).
    var preActOK = true
    var preActApps: [AppTarget] = []
    var bounds: [Rect] = [Rect(x: 51, y: 207, w: 900, h: 732)]
    var secondBounds: [Rect]?
    var rows: [ActWorld.WalkedRow]? = [
        ActWorld.WalkedRow(
            node: node(1), fingerprint: "fp_000000000000000a", role: "AXButton", secure: false),
        ActWorld.WalkedRow(
            node: node(3), fingerprint: "fp_000000000000000c", role: "AXTextField", secure: false),
    ]
    /// F050: when set, the walk runs this (e.g. `ActWalk.rows` over a FakeAXBackend) instead of `rows`.
    var walkOverride: (@Sendable (Int32) -> [ActWorld.WalkedRow]?)?
    var focus: ActWorld.Focus = .element(node(3), owner: 4242)
    var secureInput = false
    /// F120 (S-7, row 9b): how many more `inputDown` reads say a user key or button is physically down.
    var inputDownReads = 0
    var values: [Int: String] = [3: "ab"]
    var ranges: [Int: (Int, Int)] = [3: (2, 0)]
    var settable: Set<Int> = [3]
    /// F058: elements whose `kAXSelectedTextRange` is settable, and every range write (id, location, length).
    var rangeSettable: Set<Int> = [3]
    var rangeWrites: [(Int, Int, Int)] = []
    /// F058: when set, the act path's AX edit calls go to this model (`FakeTextModel.edit`) instead.
    var editOverride: ActEdit?
    var lyingSet = false
    /// What the AX write reports (security LOW 2: a timeout may still have written).
    var writeResult: ActEdit.Write = .written
    var writes: [(Int, String)] = []
    var trustedApps: [String: URL] = [
        "com.apple.Notes": URL(fileURLWithPath: "/System/Applications/Notes.app")
    ]
    var runningApps: Set<String> = []
    var opens: [URL] = []
    var appearAfterMs: Int?
    var openedAt: Int64?
    var calls: [String] = []
    /// F057: the press seam (`PressBench` sets it over a FakeAXBackend); default: no press backend.
    var press: ActPressIO = .unavailable
    /// pointer-click: the real-pointer fallback's reads (`PointerBench` sets it); default: none.
    var pointer: ActPointerIO = .unavailable
    /// Runs when the named read happens (inside it), e.g. to set the latch mid-check.
    var hooks: [String: @Sendable () -> Void] = [:]
    let layout = FakeLayout()

    private func hit(_ name: String) {
        let hook = lock.withLock { () -> (@Sendable () -> Void)? in
            calls.append(name)
            return hooks[name]
        }
        hook?()
    }

    func read<T>(_ name: String, _ value: () -> T) -> T {
        hit(name)
        return lock.withLock(value)
    }

    var world: ActWorld {
        ActWorld(
            nowNs: { self.read("now") { self.now } },
            verify: { message in
                let (override, ok) = self.read("verify") { (self.verifyOverride, self.ticketOK) }
                return override.map { $0(message) } ?? (ok ? nil : .badTicket)
            },
            bringForwardInProgress: { self.read("bring") { self.bringForwardBusy } },
            privacy: { self.read("privacy") { self.privacy } },
            isOwn: { pid, bundle in
                self.read("own") {
                    pid.map { self.ownPIDs.contains($0) } ?? false || self.ownBundles.contains(bundle)
                }
            },
            frontmostPID: { self.read("frontmost") { self.frontmost } },
            preAct: { app in
                self.read("preAct") {
                    self.preActApps.append(app)
                    return self.preActOK
                }
            },
            bounds: { _ in
                self.read("bounds") {
                    let read = self.bounds
                    if let next = self.secondBounds { self.bounds = next }
                    return read
                }
            },
            sleepMs: { ms in self.read("sleep") { self.now += Int64(ms) * 1_000_000 } },
            walk: { pid in
                let (override, rows) = self.read("walk") { (self.walkOverride, self.rows) }
                return override.map { $0(pid) } ?? rows
            },
            focus: { _ in self.read("focus") { self.focus } },
            secureInputOn: { self.read("secure") { self.secureInput } },
            userInputDown: {
                self.read("inputDown") {
                    guard self.inputDownReads > 0 else { return false }
                    self.inputDownReads -= 1
                    return true
                }
            }, layout: layout,
            edit: lock.withLock { editOverride } ?? defaultEdit,
            launcher: AppLauncher(
                trusted: { id in
                    self.read("trusted") {
                        if self.trustTimesOut { return .timedOut }
                        return self.trustedApps[id].map { .trusted($0) } ?? .untrusted
                    }
                },
                isRunning: { url, _ in
                    self.read("isRunning") {
                        if let after = self.appearAfterMs, let opened = self.openedAt,
                            self.now - opened >= Int64(after) * 1_000_000
                        {
                            return true
                        }
                        return self.runningApps.contains(url.path)
                    }
                },
                open: { url in
                    self.read("open") {
                        self.opens.append(url)
                        self.openedAt = self.now
                        return true
                    }
                }),
            press: lock.withLock { press }, pointer: lock.withLock { pointer })
    }

    static func id(_ node: AXNode) -> Int { node.handle(as: TestNode.self)?.id ?? -1 }

    /// The plain edit model: `values` and `ranges` per element; a text write replaces the selected range
    /// (F058: range-aware), a range write moves it.
    var defaultEdit: ActEdit {
        ActEdit(
            selectedRange: { n in self.read("range") { self.ranges[Self.id(n)].map { ($0.0, $0.1) } } },
            canSetSelectedText: { n in self.read("settable") { self.settable.contains(Self.id(n)) } },
            setSelectedText: { n, text in
                self.read("set") {
                    let id = Self.id(n)
                    self.writes.append((id, text))
                    if !self.lyingSet, let old = self.values[id], let range = self.ranges[id] {
                        var units = Array(old.utf16)
                        units.replaceSubrange(range.0..<range.0 + range.1, with: Array(text.utf16))
                        self.values[id] = String(decoding: units, as: UTF16.self)
                        self.ranges[id] = (range.0 + text.utf16.count, 0)
                    }
                    return self.writeResult
                }
            },
            value: { n in self.read("value") { self.values[Self.id(n)] } },
            canSetSelectedRange: { n in self.read("rangeSettable") { self.rangeSettable.contains(Self.id(n)) }
            },
            setSelectedRange: { n, location, length in
                self.read("rangeSet") {
                    let id = Self.id(n)
                    self.rangeWrites.append((id, location, length))
                    self.ranges[id] = (location, length)
                    return .written
                }
            })
    }
}

/// The ladder and executor over a FakeWorld, a FakeEventSink and a real ledger gated on the real latch.
final class ActRig: @unchecked Sendable {
    let fake = FakeWorld()
    let latch = StopLatch()
    let arming = LiveArming()
    let armTag = ArmTag()
    let replay = ReplayWindow()
    let steps = StepRecords()
    let sink: FakeEventSink
    /// F064: the process start of every pid the ledger reads (default: running, one start).
    let starts = FakeProcessStarts()
    let ledger: HeldLedger
    var endedLive = 0
    var between: @Sendable (Int) -> Void = { _ in }
    /// F058: the insert plan seam (F062 journals here) and the executor's log lines.
    var onPlan: @Sendable (InsertPlan) -> Void = { _ in }
    let notes = Box<[String]>([])
    // ActLadderTests: per-rung changes to the act itself.
    var liveFlag = true
    var armIDOverride: String?
    var expiresIn: Int64 = 1_000_000_000
    var genOverride: Int64?
    var comboOverride: String?
    var slept = 0
    /// F053: the process's focus lease and hold slot, when a test wires them (nil: the F049 ladder alone).
    var lease: FocusLease?
    var hold: HoldSlot?
    /// F185: the task fence, when a test wires one.
    var fence: TaskFence?
    let gapUptime = Ticker()
    let gapContinuous = Ticker()
    lazy var sleepGap: SleepGap = {
        let up = gapUptime
        let cont = gapContinuous
        let gap = SleepGap(uptime: { up.value }, continuous: { cont.value })
        gap.mark()
        return gap
    }()
    static let armID = "msg_armarmarm0001"
    static let pid: Int32 = 4242
    /// F064 T1: the frontmost app the whole time (row 11 compares "unchanged", not "the target").
    static let otherPid: Int32 = 100

    /// keystroke-typing: `onPost` runs on every post attempt (a fake app taking typed keys).
    init(armed: Bool = true, onPost: (@Sendable (InputEvent) -> Void)? = nil) {
        sink = FakeEventSink(onPost: onPost)
        let sink = sink
        let latch = latch
        let arming = arming
        // As in ClientApp (security LOW 6): the ledger refuses downs once the latch is set or Live ended.
        ledger = StopRelease.ledger(
            sink: sink, latch: latch, processStart: starts.source, isLive: { arming.isLive })
        if armed {
            _ = armTag.setOnce(Self.armID)
            _ = arming.tryArm()
        }
        steps.note(
            pid: Self.pid,
            StepRecords.Entry(frontmostPID: 100, bounds: fake.bounds),
            gen: 41)
    }

    var checks: ActChecks {
        ActChecks(
            latch: latch, arming: arming, armTag: armTag, replay: replay, steps: steps, world: fake.world,
            lease: lease, hold: hold, fence: fence)
    }

    var executor: ActExecutor {
        ActExecutor(
            checks: checks, ledger: ledger, endLive: { [self] in endedLive += 1 }, sleepGap: sleepGap,
            onSleep: { [self] in slept += 1 }, betweenEvents: { [self] in between($0) },
            onPlan: { [self] in onPlan($0) }, note: { [notes] line in notes.update { $0.append(line) } })
    }

    /// An act from the `act--keys` fixture, made valid for this rig (arm id, expiry, pid 4242).
    func act(
        _ args: ActArgs = .keys(combo: "cmd+shift+n"), id: String = "act_rig000001", target: String? = nil,
        focusFp: String? = "fp_000000000000000c", expiresIn: Int64 = 1_000_000_000
    ) throws -> HCMessage {
        var message = try WireFixture.message("act--keys")
        guard case .act(var body) = message.body else { throw LiveRigError.noAct }
        body.actionId = id
        body.armId = Self.armID
        body.expiresNs = fake.now + expiresIn
        body.app.bundleId = "com.apple.Notes"
        body.app.pid = Int(Self.pid)
        body.args = args
        body.focusFp = focusFp
        body.target = target.map { ActTarget(ref: "e3", fingerprint: $0) }
        message.body = .act(body)
        return message
    }

    func body(_ message: HCMessage) -> ActBody {
        guard case .act(let body) = message.body else { fatalError("not an act") }
        return body
    }

    /// The ladder, then (if it passed) the executor: what `ActPath.answer` does, minus the sleep check.
    func answer(_ message: HCMessage) -> ActExecutor.Outcome {
        switch checks.run(message, body(message)) {
        case .refused(let reason): ActExecutor.Outcome(status: .refused, reason: reason)
        case .failed(let reason): ActExecutor.Outcome(status: .failed, reason: reason)
        case .passed(let passed): executor.execute(passed)
        }
    }

    func refused(_ message: HCMessage) -> ActReason? {
        let outcome = answer(message)
        return outcome.status == .refused ? outcome.reason : nil
    }
}

/// A shareable fake clock reading for SleepGap (a class: `Mutex` can't be captured by closures).
final class Ticker: @unchecked Sendable {
    private let lock = NSLock()
    private var ns: Int64 = 0

    var value: Int64 { lock.withLock { ns } }

    func withLock(_ change: (inout Int64) -> Void) { lock.withLock { change(&ns) } }
}

/// F064: a thread-safe value for what a test's callbacks see.
final class Box<T: Sendable>: @unchecked Sendable {
    private let lock = NSLock()
    private var value: T

    init(_ value: T) {
        self.value = value
    }

    var get: T { lock.withLock { value } }

    func update(_ change: (inout T) -> Void) { lock.withLock { change(&value) } }
}
