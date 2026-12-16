import AppKit
import FixtureKit
import SwiftUI

/// The Increment button (AppKit, so `--lying-set` can lie about AX presses).
struct IncrementButtonView: NSViewRepresentable {
    let model: FixtureModel

    func makeCoordinator() -> Coordinator { Coordinator(model: model) }

    func makeNSView(context: Context) -> FixtureButton {
        let button = FixtureButton(
            title: FixtureCatalog.increment.label, target: context.coordinator,
            action: #selector(Coordinator.press))
        button.bezelStyle = .push
        button.model = model
        button.setAccessibilityIdentifier(FixtureCatalog.increment.id)
        button.setAccessibilityLabel(FixtureCatalog.increment.label)
        hide(button, model.isOpaque)
        return button
    }

    func updateNSView(_ button: FixtureButton, context: Context) {}

    private func hide(_ button: FixtureButton, _ hidden: Bool) {
        button.axHidden = hidden
        button.setAccessibilityElement(!hidden)
    }

    @MainActor final class Coordinator: NSObject {
        let model: FixtureModel
        init(model: FixtureModel) { self.model = model }
        @objc func press() { model.increment() }
    }
}

/// The counter read-back: large text for vision, slow AX value under `--slow-ax`.
struct CounterView: NSViewRepresentable {
    let value: Int
    let slowAXMilliseconds: Int?
    let isOpaque: Bool

    func makeNSView(context: Context) -> FixtureTextField {
        let label = FixtureTextField(labelWithString: String(value))
        label.font = .monospacedDigitSystemFont(ofSize: 48, weight: .semibold)
        label.slowAXMilliseconds = slowAXMilliseconds
        label.setAccessibilityIdentifier(FixtureCatalog.counter.id)
        label.setAccessibilityLabel(FixtureCatalog.counter.label)
        label.axHidden = isOpaque
        label.setAccessibilityElement(!isOpaque)
        return label
    }

    func updateNSView(_ label: FixtureTextField, context: Context) {
        let text = String(value)
        if label.stringValue != text { label.stringValue = text }
    }
}

/// The single-line Title field: slow AX value under `--slow-ax`, lying AX sets under `--lying-set`.
struct TitleFieldView: NSViewRepresentable {
    let model: FixtureModel
    let text: String

    func makeCoordinator() -> Coordinator { Coordinator(model: model) }

    func makeNSView(context: Context) -> FixtureTextField {
        let field = FixtureTextField(string: text)
        field.placeholderString = FixtureCatalog.title.label
        field.delegate = context.coordinator
        field.model = model
        field.acceptsAXValueSets = true
        field.slowAXMilliseconds = model.slowAXMilliseconds
        field.setAccessibilityIdentifier(FixtureCatalog.title.id)
        field.setAccessibilityLabel(FixtureCatalog.title.label)
        field.axHidden = model.isOpaque
        field.setAccessibilityElement(!model.isOpaque)
        return field
    }

    func updateNSView(_ field: FixtureTextField, context: Context) {
        if field.stringValue != text { field.stringValue = text }
    }

    /// Keyboard typing always reaches the model, also under `--lying-set`.
    @MainActor final class Coordinator: NSObject, NSTextFieldDelegate {
        let model: FixtureModel
        init(model: FixtureModel) { self.model = model }

        func controlTextDidChange(_ notification: Notification) {
            guard let field = notification.object as? NSTextField else { return }
            model.field = field.stringValue
        }
    }
}
