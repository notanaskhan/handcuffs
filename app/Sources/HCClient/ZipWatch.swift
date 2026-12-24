import Foundation

/// file-tools security pass M4 (ADR 0079): how a zip step waits on its process. It polls every `stepMs`: the
/// process ending is `finished`; `held` (stopped, Live ended, a newer task) calls `stop` and is `stopped`; past
/// `waitMs` the step returns `stillRunning` and the watch goes on in the background until either happens.
public enum ZipWatch {
    public enum Ended: Equatable { case finished, stopped, stillRunning }
    public static let stepMs = 100

    public static func watch(
        running: @escaping @Sendable () -> Bool, held: @escaping FileTools.Held, waitMs: Int,
        stop: @escaping @Sendable () -> Void,
        sleepMs: @escaping @Sendable (Int) -> Void = { usleep(UInt32($0) * 1000) },
        background: (@escaping @Sendable () -> Void) -> Void = {
            DispatchQueue.global(qos: .utility).async(execute: $0)
        }
    ) -> Ended {
        var waited = 0
        while running() {
            if held() != nil {
                stop()
                return .stopped
            }
            if waited >= waitMs {
                background {
                    while running() {
                        if held() != nil {
                            stop()
                            return
                        }
                        sleepMs(stepMs)
                    }
                }
                return .stillRunning
            }
            sleepMs(stepMs)
            waited += stepMs
        }
        return .finished
    }
}
