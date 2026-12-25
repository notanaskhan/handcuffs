import Darwin
import Dispatch
import Foundation
import HCAudio
import HCProtocol

// The F093 manual check (contract "Manual check tool"). Never run by `make test`. Never prompts for any
// permission and never downloads models; `probe` never starts the microphone. `listen` prints the human's
// own transcript to this terminal only, and writes no file. Ctrl-C keeps the default action (the process
// ends, which releases the microphone; nothing was stored): signal dispositions belong to HCClient's
// ExitSignals only (F033 guardrail).

/// The span, once the utterance closes.
final class SpanBox: @unchecked Sendable {
    private let lock = NSLock()
    private var span: ListenSpan?

    var value: ListenSpan? { lock.withLock { span } }
    func set(_ new: ListenSpan) { lock.withLock { span = new } }
    func clear() { lock.withLock { span = nil } }
}

func describe(_ span: ListenSpan) -> String {
    func ms(_ us: Int64?) -> String { us.map { String($0 / 1000) } ?? "-" }
    return "span outcome=\(span.outcome.rawValue) start_ms=\(ms(span.startUs)) "
        + "first_partial_ms=\(ms(span.firstPartialUs)) tail_ms=\(ms(span.tailUs)) audio_ms=\(ms(span.audioUs)) "
        + "partials=\(span.partialsSent) dropped=\(span.partialsDropped) ignored=\(span.resultsIgnored) "
        + "speech_end_ms=\(ms(span.speechEndUs)) stt_tail_ms=\(ms(span.sttTailUs)) endpointed=\(span.endpointed) "
        + "early_finalizes=\(span.earlyFinalizations)"
}

func locale(_ id: String?) -> Locale {
    id.map { Locale(identifier: $0) } ?? .current
}

/// An explicit `--locale` is used exactly; otherwise the user's preferred languages come first (SpeechLocale).
func languages(_ id: String?) -> @Sendable () -> [String] {
    if id != nil { return { [] } }
    return { Locale.preferredLanguages }
}

guard let command = SttCheckArgs.parse(Array(CommandLine.arguments.dropFirst())) else {
    print(SttCheckArgs.usage)
    exit(2)
}
let audio = RealAudioBackend()

switch command {
case .probe(let id):
    let probe = await RealSpeechBackend(preferredLanguages: languages(id)).probe(locale: locale(id))
    print("microphone \(audio.microphonePermission().rawValue)")
    print(
        "transcriber available=\(probe.transcriberAvailable) "
            + "locale=\(probe.transcriberLocale?.identifier ?? "none") assets=\(probe.transcriberAssets.rawValue) "
            + "source=\(probe.transcriberLocaleSource?.rawValue ?? "none")"
    )
    print(
        "dictation locale=\(probe.dictationLocale?.identifier ?? "none") assets=\(probe.dictationAssets.rawValue)"
    )
    switch SpeechCapability.choose(probe) {
    case .success(let engine): print("engine \(engine.kind.rawValue) \(engine.locale.identifier)")
    case .failure(let reason): print("unavailable \(reason.rawValue)")
    }
    // ADR 0065: asset status is per subscribing app (the responsible app, e.g. this terminal), not per Mac.
    print("note: asset status is for the app that runs this tool; handcuffs' own status is in its menu")
    exit(0)

case .listen(let seconds, let fast, let id, let endpoint, let runs):
    guard audio.microphonePermission() == .granted else {
        print("microphone not granted")
        exit(3)
    }
    let speech = RealSpeechBackend(fast: fast, preferredLanguages: languages(id))
    let choice = SpeechCapability.choose(await speech.probe(locale: locale(id)))
    let engine: SpeechEngine
    switch choice {
    case .success(let chosen): engine = chosen
    case .failure(let reason):
        print("unavailable \(reason.rawValue)")
        exit(4)
    }
    guard SttCheckArgs.fastAllowed(fast: fast, engine: engine.kind) else {
        print(SttCheckArgs.fastUsage)
        exit(2)
    }
    var config = ListenConfig.standard
    config.locale = locale(id)
    if !endpoint { config.endpointing.endpointAfter = nil }
    let spanBox = SpanBox()
    let controller = ListenController(
        audio: audio, speech: speech, clock: ContinuousClock(), config: config,
        isStopped: { false }, uptimeNs: { Int64(clamping: DispatchTime.now().uptimeNanoseconds) },
        send: { message in
            if case .transcript(let body) = message.body {
                print("\(body.isFinal ? "final" : "partial") \(body.audioEndUs / 1000) \(body.text)")
            }
            return true
        },
        onStatus: { print("status \($1)") }, onSpan: { spanBox.set($0) })
    let ticker = Task { await controller.runTicker(every: .milliseconds(50)) }
    var tails: [(endpointed: Bool, sttTailMs: Int64?)] = []
    for run in 1...runs {
        spanBox.clear()
        print(
            "run \(run)/\(runs) engine \(engine.kind.rawValue) \(engine.locale.identifier); "
                + "speak now for \(seconds) s")
        guard await controller.begin() == .listening else { exit(5) }
        try? await Task.sleep(for: .seconds(seconds))
        controller.end()
        for _ in 0..<300 where spanBox.value == nil {
            try? await Task.sleep(for: .milliseconds(10))
        }
        if let span = spanBox.value {
            print(describe(span))
            tails.append((span.endpointed, span.sttTailUs.map { $0 / 1000 }))
        }
    }
    ticker.cancel()
    print(SttTailSummary.line(tails))
    exit(0)
}
