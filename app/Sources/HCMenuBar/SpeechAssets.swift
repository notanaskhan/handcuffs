import Foundation
import HCAppCore
import Speech

/// ADR 0065: the app's one file that talks to Apple's speech asset inventory. It reads the model status, and
/// downloads only when `SpeechSetupModel.download()` calls `install` after the user's menu click. No analyzer,
/// no microphone, no audio: the client (HCAudio) still does all listening. The modules mirror the client's
/// configuration (HCAudio/RealSpeechProbe.swift) so the installed assets are the ones it asks for.
///
/// Docs (checked 2026-12-22, macOS 27.3 SDK Speech.swiftinterface):
/// https://developer.apple.com/documentation/speech/assetinventory
/// https://developer.apple.com/documentation/speech/assetinventory/assetinstallationrequest(supporting:)
/// https://developer.apple.com/documentation/speech/assetinstallationrequest (progress, downloadAndInstall())
/// The request auto-reserves the locale; installed assets are shared with other apps (the client included).
/// The API reports no download size, so the menu shows the language and the source (Apple) only.
struct SystemSpeechAssets: SpeechAssets {
    let locale: Locale

    func status() async -> SpeechAssetStatus {
        let found = await Self.modules(locale)
        var states: [AssetInventory.Status] = []
        for module in found.modules { states.append(await AssetInventory.status(forModules: [module])) }
        guard let id = found.id else { return .unsupported }
        if states.contains(.installed) { return .installed(locale: id) }
        if states.contains(.downloading) { return .downloading(locale: id) }
        if states.contains(.supported) { return .notInstalled(locale: id) }
        return .unsupported
    }

    func install(progress: @escaping @MainActor @Sendable (Double) -> Void) async -> SpeechInstallOutcome {
        let found = await Self.modules(locale)
        // The transcriber first (the client's first choice), else the dictation model.
        var target: (any SpeechModule)?
        for module in found.modules {
            if await AssetInventory.status(forModules: [module]) >= .downloading {
                target = module
                break
            }
        }
        guard let target else { return .failed }
        do {
            guard let request = try await AssetInventory.assetInstallationRequest(supporting: [target]) else {
                return .installed  // nil: already installed
            }
            let observation = request.progress.observe(\.fractionCompleted, options: [.initial, .new]) {
                watched, _ in
                let fraction = watched.fractionCompleted
                Task { @MainActor in progress(fraction) }
            }
            defer { observation.invalidate() }
            try await request.downloadAndInstall()
        } catch {
            return .failed
        }
        return await AssetInventory.status(forModules: [target]) == .installed ? .installed : .failed
    }

    /// The client's two engines for this locale, in its order, and the matched locale's identifier.
    static func modules(_ locale: Locale) async -> (modules: [any SpeechModule], id: String?) {
        var modules: [any SpeechModule] = []
        var id: String?
        if SpeechTranscriber.isAvailable,
            let matched = await SpeechTranscriber.supportedLocale(equivalentTo: locale)
        {
            modules.append(
                SpeechTranscriber(
                    locale: matched, transcriptionOptions: [], reportingOptions: [.volatileResults],
                    attributeOptions: [.audioTimeRange, .transcriptionConfidence]))
            id = matched.identifier
        }
        if let matched = await DictationTranscriber.supportedLocale(equivalentTo: locale) {
            modules.append(
                DictationTranscriber(
                    locale: matched, contentHints: [], transcriptionOptions: [],
                    reportingOptions: [.volatileResults],
                    attributeOptions: [.audioTimeRange, .transcriptionConfidence]))
            id = id ?? matched.identifier
        }
        return (modules, id)
    }
}
