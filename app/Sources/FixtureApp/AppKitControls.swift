import AppKit
import FixtureKit

// AppKit subclasses for the controls whose AX behaviour the launch flags change (ELEMENTS.md, "Launch flags").
// `axHidden` (--opaque) removes the view and its children from the AX tree.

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
        super.setAccessibilityValue(value)
        model.accept(stringValue)
    }

    override func isAccessibilityElement() -> Bool {
        axHidden ? false : super.isAccessibilityElement()
    }

    override func accessibilityChildren() -> [Any]? {
        axHidden ? [] : super.accessibilityChildren()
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

    override func accessibilityChildren() -> [Any]? {
        axHidden ? [] : super.accessibilityChildren()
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
