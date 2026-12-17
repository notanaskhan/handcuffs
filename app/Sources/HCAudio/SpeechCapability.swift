import Foundation
import HCProtocol

/// Why on-device speech-to-text can't run. Stable snake_case for statuses and a future wire field.
public enum SttUnavailable: String, Error, Sendable, Equatable {
    case assetsDownloading = "assets_downloading"
    case assetsNotInstalled = "assets_not_installed"
    case localeUnsupported = "locale_unsupported"
    case deviceUnsupported = "device_unsupported"
}

/// The pure engine choice (contract "Engine choice and capability").
public enum SpeechCapability {
    /// Transcriber first, the dictation model as the on-device fallback, else the most actionable reason.
    /// Only installed assets are used: downloading models needs user consent (Phase 4), never done here.
    public static func choose(_ probe: SpeechProbe) -> Result<SpeechEngine, SttUnavailable> {
        let transcriber = probe.transcriberAvailable ? probe.transcriberLocale : nil
        if let locale = transcriber, probe.transcriberAssets == .installed {
            return .success(SpeechEngine(kind: .transcriber, locale: locale))
        }
        if let locale = probe.dictationLocale, probe.dictationAssets == .installed {
            return .success(SpeechEngine(kind: .dictation, locale: locale))
        }
        var assets: [AssetState] = []
        if transcriber != nil { assets.append(probe.transcriberAssets) }
        if probe.dictationLocale != nil { assets.append(probe.dictationAssets) }
        if assets.contains(.downloading) { return .failure(.assetsDownloading) }
        if assets.contains(.supported) { return .failure(.assetsNotInstalled) }
        if probe.transcriberAvailable && probe.transcriberLocale == nil {
            return .failure(.localeUnsupported)
        }
        return .failure(.deviceUnsupported)
    }

    /// The `hello.capabilities` contribution: `on_device_stt` only when an engine is available.
    public static func helloCapabilities(_ choice: Result<SpeechEngine, SttUnavailable>) -> [ClientCapability]
    {
        if case .success = choice { return [.onDeviceStt] }
        return []
    }
}
