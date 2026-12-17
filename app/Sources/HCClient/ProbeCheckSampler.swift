import Foundation

/// When `hc-ax-probe-check` takes its observes (F065 manual check; batch A fix).
///
/// The probe counts its sample times (`ElectronProbe.settle`, `verdictAfter`) from the flag's set, which
/// happens inside the first observe, after its walk, the bundle check, the crash record and the write. So
/// the later observes are timed from the moment the first one returned, never from the tool's start: each
/// is then at least its offset after the set, and the 2.5 s / 6.0 s outcomes can't slip on a busy machine.
public enum ProbeCheckSampler {
    public static let offsets: [Duration] = [.zero, ElectronProbe.settle, ElectronProbe.verdictAfter]

    public struct Sample: Sendable {
        /// The nominal time (one of `offsets`).
        public let offset: Duration
        /// When this observe began, measured from the end of the first one (zero for the first).
        public let sinceFirst: Duration
        public let result: ObserveResult
    }

    /// Runs one observe per offset; sleeps only when the next one's time hasn't come yet.
    public static func run(
        offsets: [Duration] = offsets, now: () -> Duration, sleep: (Duration) -> Void,
        observe: () -> ObserveResult
    ) -> [Sample] {
        var samples: [Sample] = []
        var anchor: Duration?
        for offset in offsets {
            var since = Duration.zero
            if let anchor {
                let wait = anchor + offset - now()
                if wait > .zero { sleep(wait) }
                since = now() - anchor
            }
            let result = observe()
            if anchor == nil { anchor = now() }
            samples.append(Sample(offset: offset, sinceFirst: since, result: result))
        }
        return samples
    }
}
