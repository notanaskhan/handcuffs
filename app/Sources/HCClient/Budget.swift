import Dispatch
import Synchronization

/// F049 W2: runs a blocking check on a background queue and waits at most `ms`. Nil when it ran past the
/// budget (the work keeps running, its result is dropped); otherwise its value.
public enum Budget {
    public static func run<T: Sendable>(ms: Int, _ work: @escaping @Sendable () -> T) -> T? {
        let box = Mutex<T?>(nil)
        let done = DispatchSemaphore(value: 0)
        DispatchQueue.global(qos: .userInitiated).async {
            let value = work()
            box.withLock { $0 = value }
            done.signal()
        }
        guard done.wait(timeout: .now() + .milliseconds(ms)) == .success else { return nil }
        return box.withLock { $0 }
    }
}
