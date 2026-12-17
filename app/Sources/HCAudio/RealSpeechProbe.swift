import AVFAudio
import CoreMedia
import Foundation
import Speech

/// Facts about the on-device recognizer, and the one place its modules are configured (ADR 0016).
/// Compiled, never run in tests. Reads asset status only: it never requests, reserves or downloads models.
///
/// Docs (checked 2026-12-17; 27.3 SDK interface checked): SpeechTranscriber.isAvailable,
/// supportedLocale(equivalentTo:), DictationTranscriber, AssetInventory.status(forModules:)
/// https://developer.apple.com/documentation/speech/assetinventory
enum RealSpeechProbe {
    static func probe(locale: Locale, fast: Bool) async -> SpeechProbe {
        let available = SpeechTranscriber.isAvailable
        let transcriberLocale = await SpeechTranscriber.supportedLocale(equivalentTo: locale)
        var transcriberAssets = AssetState.unsupported
        if available, let transcriberLocale {
            let module = transcriber(transcriberLocale, fast: fast)
            transcriberAssets = state(await AssetInventory.status(forModules: [module]))
        }
        let dictationLocale = await DictationTranscriber.supportedLocale(equivalentTo: locale)
        var dictationAssets = AssetState.unsupported
        if let dictationLocale {
            let module = dictation(dictationLocale)
            dictationAssets = state(await AssetInventory.status(forModules: [module]))
        }
        return SpeechProbe(
            transcriberAvailable: available, transcriberLocale: transcriberLocale,
            transcriberAssets: transcriberAssets, dictationLocale: dictationLocale,
            dictationAssets: dictationAssets)
    }

    /// Volatile results for partials; time ranges and confidence for timings and name checks. `.fastResults`
    /// ("faster but also less accurate") only when asked (hc-stt-check --fast).
    static func transcriber(_ locale: Locale, fast: Bool) -> SpeechTranscriber {
        let reporting: Set<SpeechTranscriber.ReportingOption> =
            fast ? [.volatileResults, .fastResults] : [.volatileResults]
        return SpeechTranscriber(
            locale: locale, transcriptionOptions: [], reportingOptions: reporting,
            attributeOptions: [.audioTimeRange, .transcriptionConfidence])
    }

    /// The on-device dictation model (the same models SFSpeech-on-device used; no network-only locales).
    static func dictation(_ locale: Locale) -> DictationTranscriber {
        DictationTranscriber(
            locale: locale, contentHints: [], transcriptionOptions: [], reportingOptions: [.volatileResults],
            attributeOptions: [.audioTimeRange, .transcriptionConfidence])
    }

    static func state(_ status: AssetInventory.Status) -> AssetState {
        switch status {
        case .installed: .installed
        case .supported: .supported
        case .downloading: .downloading
        case .unsupported: .unsupported
        @unknown default: .unsupported
        }
    }

    /// Media time fields for the pure mapping (`AudioTime`).
    static func raw(_ time: CMTime) -> RawTime {
        RawTime(
            value: time.value, timescale: time.timescale, isValid: time.isValid,
            isIndefinite: time.isIndefinite,
            isPositiveInfinity: time.isPositiveInfinity, isNegativeInfinity: time.isNegativeInfinity)
    }

    /// One recognizer result as plain facts: range, finalization, best text, per-run confidence.
    static func result(range: CMTimeRange, finalizedThrough: CMTime, text: AttributedString) -> SpeechResult {
        var confidences: [Double] = []
        for run in text.runs {
            if let value = run[AttributeScopes.SpeechAttributes.ConfidenceAttribute.self] {
                confidences.append(value)
            }
        }
        return SpeechResult(
            rangeStart: raw(range.start), rangeEnd: raw(range.end), finalizedThrough: raw(finalizedThrough),
            text: String(text.characters), confidences: confidences)
    }

    static func spec(_ format: AVAudioFormat) -> AudioFormatSpec? {
        let sample: AudioFormatSpec.Sample
        switch format.commonFormat {
        case .pcmFormatInt16: sample = .int16
        case .pcmFormatFloat32: sample = .float32
        default: return nil
        }
        guard format.sampleRate >= 1, format.sampleRate <= 384_000, format.channelCount == 1 else {
            return nil
        }
        return AudioFormatSpec(sampleRate: Int(format.sampleRate), channels: 1, sample: sample)
    }
}
