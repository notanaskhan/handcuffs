import Foundation

/// The serial queue the controller uses for work triggered from audio callbacks (the tap thread or a
/// device-change notification), so the engine is never stopped from inside its own tap.
public enum ListenQueue {
    public static let label = "handcuffs.listen.audio"
    /// Set on the queue, so a backend (or a test) can tell it runs there.
    public static let key = DispatchSpecificKey<String>()

    public static func make() -> DispatchQueue {
        let queue = DispatchQueue(label: label)
        queue.setSpecific(key: key, value: label)
        return queue
    }
}
