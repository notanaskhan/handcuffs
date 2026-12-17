import Carbon.HIToolbox
import Dispatch
import Foundation

/// F049 (ADR 0033): the current keyboard layout through Text Input Sources. Compiled and type-checked,
/// never called by tests (guardrail G2: built only in ClientApp).
///
/// - `TISCopyCurrentKeyboardLayoutInputSource` + `kTISPropertyUnicodeKeyLayoutData`, then `UCKeyTranslate`
///   for keycodes 0–127 with `kUCKeyActionDown`, the combo's `modifierKeyState`, no dead-key state.
/// - TIS is treated as main-thread-only (ADR 0033): the read hops to the main queue and waits at most
///   `hopTimeout`; a timeout (the main queue not serviced) reads as no layout, so character combos are
///   refused rather than guessed.
/// - A layout without Unicode layout data, or one that isn't ASCII-capable, is no layout.
public struct RealKeyLayoutSource: KeyLayoutSource {
    public static let hopTimeout: DispatchTimeInterval = .milliseconds(100)

    public init() {}

    public func table(modifiers: Set<Modifier>) -> [UInt16: String]? {
        if Thread.isMainThread { return Self.read(modifiers: modifiers) }
        let box = Box()
        let done = DispatchSemaphore(value: 0)
        DispatchQueue.main.async {
            box.set(Self.read(modifiers: modifiers))
            done.signal()
        }
        guard done.wait(timeout: .now() + Self.hopTimeout) == .success else { return nil }
        return box.value
    }

    private final class Box: @unchecked Sendable {
        private let lock = NSLock()
        private var stored: [UInt16: String]?
        var value: [UInt16: String]? { lock.withLock { stored } }
        func set(_ value: [UInt16: String]?) { lock.withLock { stored = value } }
    }

    /// `(EventModifiers >> 8) & 0xFF`, as `UCKeyTranslate` wants it.
    static func modifierState(_ modifiers: Set<Modifier>) -> UInt32 {
        var flags = 0
        if modifiers.contains(.command) { flags |= cmdKey }
        if modifiers.contains(.shift) { flags |= shiftKey }
        if modifiers.contains(.option) { flags |= optionKey }
        if modifiers.contains(.control) { flags |= controlKey }
        return UInt32((flags >> 8) & 0xFF)
    }

    static func read(modifiers: Set<Modifier>) -> [UInt16: String]? {
        guard let source = TISCopyCurrentKeyboardLayoutInputSource()?.takeRetainedValue(),
            let capable = TISGetInputSourceProperty(source, kTISPropertyInputSourceIsASCIICapable),
            CFBooleanGetValue(Unmanaged<CFBoolean>.fromOpaque(capable).takeUnretainedValue()),
            let raw = TISGetInputSourceProperty(source, kTISPropertyUnicodeKeyLayoutData)
        else { return nil }
        let data = Unmanaged<CFData>.fromOpaque(raw).takeUnretainedValue() as Data
        let state = modifierState(modifiers)
        let keyboard = UInt32(LMGetKbdType())
        return data.withUnsafeBytes { bytes -> [UInt16: String]? in
            guard let layout = bytes.baseAddress?.assumingMemoryBound(to: UCKeyboardLayout.self) else {
                return nil
            }
            var table: [UInt16: String] = [:]
            for code in UInt16(0)...127 {
                var dead: UInt32 = 0
                var length = 0
                var chars = [UniChar](repeating: 0, count: 4)
                let status = UCKeyTranslate(
                    layout, code, UInt16(kUCKeyActionDown), state, keyboard,
                    OptionBits(1 << kUCKeyTranslateNoDeadKeysBit), &dead, chars.count, &length, &chars)
                if status == noErr, length > 0 {
                    table[code] = String(utf16CodeUnits: chars, count: length)
                }
            }
            return table
        }
    }
}
