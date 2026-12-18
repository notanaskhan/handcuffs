import Foundation
import HCAccess
import HCClient

/// F058 (docs/sprints/F058.md § 4): one editable element's attributed text, as AppKit's NSTextView behaves
/// for AX: `kAXSelectedText` replaces the selected range, the new text takes the attributes of the unit
/// before it, no other unit changes, and the caret lands after the text. Offsets are UTF-16 units. Every
/// call is logged (`log`), and `after[name]` runs right after the named call, outside the lock (a user
/// typing, a focus move, a stop). Only node `id` is this element; any other node has no text.
final class FakeTextModel: @unchecked Sendable {
    let lock = NSLock()
    let id: Int
    /// The text, one entry per UTF-16 unit, with its "bold" attribute.
    private(set) var units: [UInt16]
    private(set) var bold: [Bool]
    var selection: (location: Int, length: Int)
    var rangeSettable = true
    var textSettable = true
    var valueReadable = true
    var rangeReadable = true
    /// The range write reports `rangeResult` but nothing moves.
    var ignoresRange = false
    /// The text write reports `textResult` but nothing changes (FixtureApp `--lying-set` style).
    var lyingText = false
    /// The text write lands at this offset instead of the selection.
    var writesAt: Int?
    /// The text write also adds this after the text.
    var appendsExtra: String?
    var rangeResult: ActEdit.Write = .written
    var textResult: ActEdit.Write = .written
    /// With a `.failed` / `.timedOut` text result: whether the text still landed (an app that wrote and
    /// reported an error).
    var writesDespiteError = false
    private(set) var log: [String] = []
    var after: [String: @Sendable () -> Void] = [:]

    init(id: Int = 3, _ runs: [(String, Bool)], caret: Int, length: Int = 0) {
        self.id = id
        var units: [UInt16] = []
        var bold: [Bool] = []
        for (text, isBold) in runs {
            units += Array(text.utf16)
            bold += Array(repeating: isBold, count: text.utf16.count)
        }
        self.units = units
        self.bold = bold
        selection = (caret, length)
    }

    var value: String { lock.withLock { String(decoding: units, as: UTF16.self) } }
    var utf16: [UInt16] { lock.withLock { units } }
    /// The bold units, as text (one run in every test that uses it).
    var boldText: String {
        lock.withLock { String(decoding: zip(units, bold).filter(\.1).map(\.0), as: UTF16.self) }
    }

    /// The bold flags of the units of `text`'s first occurrence (nil when absent).
    func boldFlags(of text: String) -> [Bool]? {
        lock.withLock {
            let needle = Array(text.utf16)
            guard needle.count <= units.count else { return nil }
            for start in 0...(units.count - needle.count)
            where Array(units[start..<start + needle.count]) == needle {
                return Array(bold[start..<start + needle.count])
            }
            return nil
        }
    }

    func update(_ change: (FakeTextModel) -> Void) { lock.withLock { change(self) } }

    /// Replaces the whole text with `text` in plain style (an app re-encoding the value, a user's edit).
    func replaceValue(_ text: String) {
        lock.withLock {
            units = Array(text.utf16)
            bold = Array(repeating: false, count: units.count)
        }
    }

    /// The user types `text` at the caret.
    func type(_ text: String) {
        lock.withLock { splice(at: selection.location, length: selection.length, Array(text.utf16)) }
    }

    func select(_ location: Int, _ length: Int) { lock.withLock { selection = (location, length) } }

    var calls: [String] { lock.withLock { log } }
    var textWrites: Int { calls.filter { $0.hasPrefix("text-set") }.count }
    var rangeWrites: [String] { calls.filter { $0.hasPrefix("range-set") } }

    private func splice(at location: Int, length: Int, _ inserted: [UInt16]) {
        let attribute = location > 0 ? bold[location - 1] : (bold.first ?? false)
        units.replaceSubrange(location..<location + length, with: inserted)
        bold.replaceSubrange(
            location..<location + length, with: Array(repeating: attribute, count: inserted.count))
        selection = (location + inserted.count, 0)
    }

    private func call<T>(_ name: String, _ body: () -> T) -> T {
        let (result, hook) = lock.withLock { () -> (T, (@Sendable () -> Void)?) in
            log.append(name)
            return (body(), after[name.components(separatedBy: "(").first ?? name])
        }
        hook?()
        return result
    }

    private func mine(_ node: AXNode) -> Bool { FakeWorld.id(node) == id }

    var edit: ActEdit {
        ActEdit(
            selectedRange: { node in
                guard self.mine(node) else { return nil }
                return self.call("range-get") { self.rangeReadable ? self.selection : nil }
            },
            canSetSelectedText: { node in
                self.mine(node) && self.call("can-text") { self.textSettable }
            },
            setSelectedText: { node, text in
                guard self.mine(node) else { return .failed }
                return self.call("text-set(\(text))") {
                    let lands = self.textResult == .written || self.writesDespiteError
                    if lands, !self.lyingText {
                        let inserted = Array(text.utf16) + Array((self.appendsExtra ?? "").utf16)
                        if let at = self.writesAt {
                            self.splice(at: at, length: 0, inserted)
                        } else {
                            self.splice(at: self.selection.location, length: self.selection.length, inserted)
                        }
                    }
                    return self.textResult
                }
            },
            value: { node in
                guard self.mine(node) else { return nil }
                return self.call("value") {
                    guard self.valueReadable, self.units.count <= ActExecutor.readBackMax else { return nil }
                    return String(decoding: self.units, as: UTF16.self)
                }
            },
            canSetSelectedRange: { node in
                self.mine(node) && self.call("can-range") { self.rangeSettable }
            },
            setSelectedRange: { node, location, length in
                guard self.mine(node) else { return .failed }
                return self.call("range-set(\(location),\(length))") {
                    if self.rangeResult == .written, !self.ignoresRange,
                        location >= 0, length >= 0, location + length <= self.units.count
                    {
                        self.selection = (location, length)
                    }
                    return self.rangeResult
                }
            })
    }
}
