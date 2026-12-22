import Foundation
import HCAccess
import HCClient
import HCInput
import HCProtocol
import Testing

/// keystroke-typing (F184): an `ActRig` whose target (node 3, `…0c`) is a `FakeTextModel` that ignores AX text
/// writes (Chrome web field style) but takes typed keys: a key event's Unicode string lands at the caret,
/// Shift+Return is a line break, and a bare Return is recorded (it must never happen).
final class TypeBench: @unchecked Sendable {
    static let target = "fp_000000000000000c"
    static let button = "fp_000000000000000a"
    let rig: ActRig
    let model: FakeTextModel
    let app: FakeTyping

    init(_ text: String = "", caret: Int? = nil, role: String = "AXSearchField", ignoresAX: Bool = true) {
        let model = FakeTextModel([(text, false)], caret: caret ?? text.utf16.count)
        let app = FakeTyping(model)
        self.model = model
        self.app = app
        rig = ActRig(onPost: { app.take($0) })
        model.lyingText = ignoresAX
        rig.fake.rows = [
            ActWorld.WalkedRow(node: node(1), fingerprint: Self.button, role: "AXButton", secure: false),
            ActWorld.WalkedRow(node: node(3), fingerprint: Self.target, role: role, secure: false),
        ]
        var edit = model.edit
        let fake = rig.fake
        edit.setFocused = { target in
            fake.read("setFocused") {
                if app.takesFocus { fake.focus = .element(target, owner: ActRig.pid) }
                return .written
            }
        }
        rig.fake.editOverride = edit
    }

    func insert(_ text: String, _ at: InsertPosition = .end, focusFp: String? = TypeBench.target) throws
        -> ActExecutor.Outcome
    {
        rig.answer(try rig.act(.insert(text: text, at: at), target: Self.target, focusFp: focusFp))
    }

    func set(_ text: String, focusFp: String? = TypeBench.target) throws -> ActExecutor.Outcome {
        rig.answer(try rig.act(.set(text: text), target: Self.target, focusFp: focusFp))
    }

    /// The typed stream the sink saw: each Unicode down's string, `\n` for a Shift+Return down.
    var typedStream: String {
        var out: [UInt16] = []
        for event in rig.sink.events where event.down {
            if case .key(TextType.returnKey) = event.input, event.flags.contains(.shift) { out.append(0x0A) }
            if case .key(TextType.carrierKey) = event.input { out += event.text }
        }
        return String(decoding: out, as: UTF16.self)
    }

    var downs: [InputEvent] { rig.sink.events.filter(\.down) }
}

/// The fake app's keyboard handling, outside the ledger (the sink's `onPost` hook).
final class FakeTyping: @unchecked Sendable {
    let model: FakeTextModel
    private let lock = NSLock()
    private var _bareReturns = 0
    private var _translatesKeycode = false
    private var _takesFocus = true
    /// Runs after each typed Unicode key down (e.g. to move the focus after the n-th).
    var afterKey: (@Sendable (Int) -> Void)?
    private var keys = 0

    init(_ model: FakeTextModel) {
        self.model = model
    }

    var bareReturns: Int { lock.withLock { _bareReturns } }
    var translatesKeycode: Bool {
        get { lock.withLock { _translatesKeycode } }
        set { lock.withLock { _translatesKeycode = newValue } }
    }
    var takesFocus: Bool {
        get { lock.withLock { _takesFocus } }
        set { lock.withLock { _takesFocus = newValue } }
    }

    func take(_ event: InputEvent) {
        guard event.down, case .key(let code) = event.input else { return }
        if code == TextType.returnKey {
            if event.flags.contains(.shift) { model.type("\n") } else { lock.withLock { _bareReturns += 1 } }
            return
        }
        guard code == TextType.carrierKey else { return }
        // An app that ignores the Unicode string types the keycode's own letter (Apple's Discussion).
        model.type(translatesKeycode ? "a" : String(decoding: event.text, as: UTF16.self))
        let count = lock.withLock { () -> Int in
            keys += 1
            return keys
        }
        afterKey?(count)
    }
}
