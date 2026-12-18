import AppKit
import FixtureKit

// AppKit subclasses for the controls whose AX behaviour the launch flags change (ELEMENTS.md, "Launch flags").
// `axHidden` (--opaque) removes the view and its children from the AX tree.
//
// The two NSControl subclasses (FixtureTextField, FixtureButton) must not call `setAccessibilityElement(_:)`
// nor override `accessibilityChildren()`: inside SwiftUI's NSViewRepresentable host either one made the control
// read as role AXUnknown, or list itself as its own AX child (seen live on macOS 27.2). They hide only through
// the `isAccessibilityElement()` override, so AppKit's own AXButton / AXTextField / AXStaticText role shows.

/// The counter label and the Title field. `--slow-ax` delays `accessibilityValue()`; under `--lying-set`
/// the Title field's `setAccessibilityValue(_:)` returns without changing anything.
final class FixtureTextField: NSTextField {
    weak var model: FixtureModel?
    var slowAXMilliseconds: Int?
    var acceptsAXValueSets = false
    var axHidden = false

    override func accessibilityValue() -> String? {
        if let slowAXMilliseconds {
            // Deliberate main-thread sleep, fixture only: makes AX reads slower than the walk timeout.
            Thread.sleep(forTimeInterval: Double(slowAXMilliseconds) / 1000)
        }
        return super.accessibilityValue()
    }

    override func setAccessibilityValue(_ value: Any?) {
        guard acceptsAXValueSets, let model else { return }
        // --lying-set: AX reports success, the value stays as it was.
        guard model.allowsAXWrites else { return }
        // NSTextField's own setter leaves `stringValue` unchanged (seen live), so set it here.
        let text = (value as? String) ?? (value as? NSAttributedString)?.string ?? ""
        stringValue = text
        model.accept(text)
    }

    override func isAccessibilityElement() -> Bool {
        axHidden ? false : super.isAccessibilityElement()
    }
}

/// The Increment button. Under `--lying-set`, `accessibilityPerformPress()` reports success and does nothing;
/// mouse clicks still work.
final class FixtureButton: NSButton {
    weak var model: FixtureModel?
    var axHidden = false

    override func accessibilityPerformPress() -> Bool {
        if let model, !model.allowsAXWrites { return true }
        return super.accessibilityPerformPress()
    }

    override func isAccessibilityElement() -> Bool {
        axHidden ? false : super.isAccessibilityElement()
    }
}

/// The scroll view around Notes; hides itself and its children under `--opaque`.
final class FixtureScrollView: NSScrollView {
    var axHidden = false

    override func isAccessibilityElement() -> Bool {
        axHidden ? false : super.isAccessibilityElement()
    }

    override func accessibilityChildren() -> [Any]? {
        axHidden ? [] : super.accessibilityChildren()
    }
}

/// The Notes rich text view; hides itself under `--opaque`.
final class FixtureTextView: NSTextView {
    var axHidden = false

    override func isAccessibilityElement() -> Bool {
        axHidden ? false : super.isAccessibilityElement()
    }

    override func accessibilityChildren() -> [Any]? {
        axHidden ? [] : super.accessibilityChildren()
    }
}
