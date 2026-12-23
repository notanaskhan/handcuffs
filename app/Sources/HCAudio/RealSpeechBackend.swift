import AVFAudio
import CoreMedia
import Foundation
import Speech

/// On-device speech-to-text with SpeechAnalyzer (ADR 0016; macOS 26 APIs only). Compiled, never run in
/// tests. Analyzer modules don't send the user's voice to Apple's servers; the network-capable legacy
/// recognizer is banned repo-wide by a guardrail.
///
/// Sequence per utterance: module → bestAvailableAudioFormat → SpeechAnalyzer(.lingering) →
/// prepareToAnalyze → start(inputSequence:); end: finalizeAndFinishThroughEndOfInput; cancel:
/// cancelAndFinishNow. Docs (checked 2026-12-17): https://developer.apple.com/documentation/speech/speechanalyzer
public final class RealSpeechBackend: SpeechBackend {
    private let fast: Bool

    /// `fast` (2026-12-23, live): without `.fastResults` SpeechTranscriber's volatile results come in ~4 s bursts,
    /// so the app's words-stable settle (PTTSettle, 1.5 s) ended every utterance ~5.8 s in, mid-sentence. With
    /// it the words update as they're spoken; the accuracy trade (F094) matters less than never cutting off.
    public init(fast: Bool = true) {
        self.fast = fast
    }

    public func probe(locale: Locale) async -> SpeechProbe {
        await RealSpeechProbe.probe(locale: locale, fast: fast)
    }

    public func startSession(engine: SpeechEngine) async throws(SpeechBackendError) -> any SpeechSession {
        let (results, stream) = AsyncThrowingStream.makeStream(of: SpeechResult.self)
        let modules: [any SpeechModule]
        let forward: Task<Void, Never>
        switch engine.kind {
        case .transcriber:
            let module = RealSpeechProbe.transcriber(engine.locale, fast: fast)
            forward = Self.forward(module.results, into: stream)
            modules = [module]
        case .dictation:
            let module = RealSpeechProbe.dictation(engine.locale)
            forward = Self.forward(module.results, into: stream)
            modules = [module]
        }
        guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: modules),
            let spec = RealSpeechProbe.spec(format)
        else {
            forward.cancel()
            throw .noAudioFormat
        }
        let (inputs, input) = AsyncStream.makeStream(of: AnalyzerInput.self)
        let analyzer = SpeechAnalyzer(
            modules: modules,
            options: SpeechAnalyzer.Options(priority: .userInitiated, modelRetention: .lingering))
        do {
            try await analyzer.prepareToAnalyze(in: format)
            try await analyzer.start(inputSequence: inputs)
        } catch {
            input.finish()
            await analyzer.cancelAndFinishNow()
            forward.cancel()
            throw .failed(code: (error as NSError).code)
        }
        return RealSpeechSession(analyzer: analyzer, input: input, format: spec, results: results)
    }

    /// Re-yields a module's results (an opaque async sequence) as plain facts into the seam's stream.
    private static func forward<Results: AsyncSequence & Sendable>(
        _ source: Results, into stream: AsyncThrowingStream<SpeechResult, any Error>.Continuation
    ) -> Task<Void, Never> where Results.Element: SpeechModuleResult & TextResult {
        Task {
            do {
                for try await result in source {
                    stream.yield(
                        RealSpeechProbe.result(
                            range: result.range, finalizedThrough: result.resultsFinalizationTime,
                            text: result.text))
                }
                stream.finish()
            } catch {
                stream.finish(throwing: SpeechBackendError.failed(code: (error as NSError).code))
            }
        }
    }
}

/// The `text` both transcribers' results carry.
protocol TextResult {
    var text: AttributedString { get }
}

extension SpeechTranscriber.Result: TextResult {}
extension DictationTranscriber.Result: TextResult {}

/// One utterance's analyzer. Buffers go in with their converted-frame start time; nothing is stored.
final class RealSpeechSession: SpeechSession, @unchecked Sendable {
    private let analyzer: SpeechAnalyzer
    private let input: AsyncStream<AnalyzerInput>.Continuation
    let format: AudioFormatSpec
    let results: AsyncThrowingStream<SpeechResult, any Error>

    init(
        analyzer: SpeechAnalyzer, input: AsyncStream<AnalyzerInput>.Continuation, format: AudioFormatSpec,
        results: AsyncThrowingStream<SpeechResult, any Error>
    ) {
        self.analyzer = analyzer
        self.input = input
        self.format = format
        self.results = results
    }

    func feed(_ chunk: AudioChunk) {
        guard let payload = chunk.payload as? RealPCMPayload, chunk.sampleRate > 0 else { return }
        let start = CMTime(value: chunk.startFrame, timescale: CMTimeScale(chunk.sampleRate))
        input.yield(AnalyzerInput(buffer: payload.buffer, bufferStartTime: start))
    }

    /// F094's early finalize: everything heard through `throughUs` is finalized; the session continues.
    /// https://developer.apple.com/documentation/speech/speechanalyzer/finalize(through:) (macOS 26.0+)
    func finalize(throughUs: Int64) async throws(SpeechBackendError) {
        do {
            try await analyzer.finalize(through: CMTime(value: throughUs, timescale: 1_000_000))
        } catch {
            throw .failed(code: (error as NSError).code)
        }
    }

    func finish() async throws(SpeechBackendError) {
        input.finish()
        do {
            try await analyzer.finalizeAndFinishThroughEndOfInput()
        } catch {
            throw .failed(code: (error as NSError).code)
        }
    }

    func cancel() async {
        input.finish()
        await analyzer.cancelAndFinishNow()
    }
}
