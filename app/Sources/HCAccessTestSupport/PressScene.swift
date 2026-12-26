import Foundation
import HCAccess

/// F057: a small app for the press tests (synthetic data only): window "Counter" > group > [Increment button,
/// Counter static text "0", `extras` more buttons]. The Increment button is enabled and offers AXPress; the
/// window is the app's focused window. `pressIncrements()` makes a press add 1 to the counter.
public struct PressScene {
    public let backend: FakeAXBackend
    public let window: Int
    public let group: Int
    public let target: Int
    public let counter: Int
    public let extras: [Int]

    /// `groupRole` "AXWebArea" puts the controls in web content (engine R3 item 4: web taps click for real).
    public init(
        role: String = "AXButton", title: String = "Increment", extras: Int = 3, groupRole: String = "AXGroup"
    ) {
        let fake = FakeAXBackend()
        let rect = { (x: Double, y: Double, w: Double, h: Double) in AXRect(x: x, y: y, width: w, height: h) }
        window = fake.add(.init(role: "AXWindow", title: "Counter", frame: rect(100, 100, 800, 600)))
        let group = fake.add(.init(role: groupRole, frame: rect(100, 100, 800, 600)), under: window)
        self.group = group
        target = fake.add(.init(role: role, title: title, frame: rect(120, 140, 120, 32)), under: group)
        fake.update(target) { element in
            element.enabled = true
            element.actions = ["AXPress"]
        }
        counter = fake.add(
            .init(role: "AXStaticText", value: .string("0"), frame: rect(260, 140, 140, 32)), under: group)
        self.extras =
            (0..<extras).map { n in
                fake.add(
                    .init(
                        role: "AXButton", title: "Extra \(n)", frame: rect(420 + Double(n) * 90, 140, 80, 32)),
                    under: group)
            }
        fake.focusedWindow = window
        backend = fake
    }

    /// Each press adds 1 to the Counter's value.
    public func pressIncrements() {
        let counter = counter
        backend.onPress = { fake, _ in
            fake.update(counter) { element in
                if case .string(let text) = element.value, let n = Int(text) {
                    element.value = .string("\(n + 1)")
                }
            }
        }
    }

    /// Adds a sibling under the group; returns its index.
    @discardableResult
    public func addSibling(_ element: FakeAXBackend.Element) -> Int {
        backend.add(element, under: group)
    }
}
