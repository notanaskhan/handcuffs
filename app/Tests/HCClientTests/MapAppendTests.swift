import Foundation
import HCAccess
import HCInput
import HCProtocol
import Testing

@testable import HCClient

/// v1.32 `append` (2026-12-26 editing: appending failed 5/5 in the launch test) on fakes: the caret goes to
/// the end (cmd+Down), nothing is selected or replaced, the text is typed and read back at the end.
@Suite struct MapAppendTests {
    /// A field holding "Hello" with the caret at 2; cmd+Down moves it to the end when `moves`; typed keys go
    /// in at the caret (as a real field does).
    func field(moves: Bool = true, role: String = "AXTextField") -> MapRig {
        let r = MapRig()
        let ax = r.ax
        if role != "AXTextField" { ax.lock.withLock { ax.reads[13]?.role = role } }
        r.version = r.store.build(pid: CuRig.pid, text: nil, boxes: false)?.version ?? 0
        ax.setFocus(13)
        let text = Locked<[UInt16]>(Array("Hello".utf16))
        let caret = Locked<Int>(2)
        @Sendable func show() {
            ax.setValue(13, String(decoding: text.get(), as: UTF16.self))
            ax.setAttr(13, "AXNumberOfCharacters", String(text.get().count))
            ax.setAttr(13, "AXSelectedTextRange", "\(caret.get()),0")
        }
        show()
        r.cu.sink.afterPost = { e in
            guard e.down else { return }
            if e.input == .key(125), e.flags.contains(.command) {
                if moves { caret.set(text.get().count) }
            } else if e.input == .key(36), e.flags.contains(.shift) {
                var t = text.get()
                t.insert(10, at: caret.get())
                text.set(t)
                caret.set(caret.get() + 1)
            } else if !e.text.isEmpty {
                var t = text.get()
                t.insert(contentsOf: e.text, at: caret.get())
                text.set(t)
                caret.set(caret.get() + e.text.count)
            }
            show()
        }
        return r
    }

    func selectAlls(_ r: MapRig) -> Int {
        r.cu.sink.events.filter { $0.down && $0.input == .key(0) && $0.flags.contains(.command) }.count
    }

    @Test func theTextGoesInAtTheEndAndIsReadBackThere() throws {
        let r = field()
        let done = try r.act("append", "Search", role: "AXTextField", expected: "text", text: " world")
        #expect(done.outcome?.outcome == .confirmed && done.outcome?.effectSeen == .text)
        #expect(r.ax.value(mn(13), max: 100) == "Hello world" && selectAlls(r) == 0)
    }

    @Test func aCaretThatNeverReachesTheEndIsNeverTypedAt() throws {
        let r = field(moves: false)
        let done = try r.act("append", "Search", role: "AXTextField", expected: "text", text: " world")
        #expect(done.status == .failed && r.ax.value(mn(13), max: 100) == "Hello")
        #expect(r.cu.sink.events.filter { !$0.text.isEmpty }.isEmpty)
    }

    @Test func aNewLineIsShiftReturnInATextAreaOnly() throws {
        let area = field(role: "AXTextArea")
        let done = try area.act("append", "Search", role: "AXTextArea", expected: "text", text: "\nbuy milk")
        #expect(done.outcome?.outcome == .confirmed)
        #expect(area.ax.value(mn(13), max: 100) == "Hello\nbuy milk")
        let line = field()
        let refused = try line.act("append", "Search", role: "AXTextField", expected: "text", text: "\nx")
        #expect(refused.reason == .unsupported && line.ax.value(mn(13), max: 100) == "Hello")
        let password = try MapRig().act(
            "append", "Password", role: "AXSecureTextField", expected: "text", text: "x", sensitive: true)
        #expect(password.reason == .secureField)
    }
}
