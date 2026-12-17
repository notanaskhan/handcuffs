import Foundation
import HCAudio
import HCProtocol
import Testing

/// Test step 2 (part): engine choice and the capability report; both engines are SpeechAnalyzer modules.
extension HCAudioTests {
    private static let en = Locale(identifier: "en_US")

    private static func probe(
        available: Bool = true, transcriber: Locale? = en, transcriberAssets: AssetState = .installed,
        dictation: Locale? = en, dictationAssets: AssetState = .installed
    ) -> SpeechProbe {
        SpeechProbe(
            transcriberAvailable: available, transcriberLocale: transcriber,
            transcriberAssets: transcriberAssets,
            dictationLocale: dictation, dictationAssets: dictationAssets)
    }

    @Test func theTranscriberIsPreferred() {
        #expect(
            SpeechCapability.choose(Self.probe())
                == .success(SpeechEngine(kind: .transcriber, locale: Self.en)))
    }

    @Test func dictationIsTheOnDeviceFallback() {
        #expect(
            SpeechCapability.choose(Self.probe(available: false))
                == .success(SpeechEngine(kind: .dictation, locale: Self.en)))
        #expect(
            SpeechCapability.choose(Self.probe(transcriberAssets: .supported))
                == .success(SpeechEngine(kind: .dictation, locale: Self.en)))
        #expect(
            SpeechCapability.choose(Self.probe(transcriber: nil))
                == .success(SpeechEngine(kind: .dictation, locale: Self.en)))
    }

    @Test func unavailableReasonsAreTheMostActionable() {
        #expect(
            SpeechCapability.choose(Self.probe(transcriberAssets: .downloading, dictationAssets: .supported))
                == .failure(.assetsDownloading))
        #expect(
            SpeechCapability.choose(Self.probe(transcriberAssets: .supported, dictationAssets: .supported))
                == .failure(.assetsNotInstalled))
        #expect(
            SpeechCapability.choose(Self.probe(transcriber: nil, dictation: nil))
                == .failure(.localeUnsupported))
        #expect(
            SpeechCapability.choose(
                Self.probe(
                    available: false, transcriber: nil, transcriberAssets: .unsupported, dictation: nil,
                    dictationAssets: .unsupported)) == .failure(.deviceUnsupported))
        #expect(SttUnavailable.assetsNotInstalled.rawValue == "assets_not_installed")
        #expect(SttUnavailable.deviceUnsupported.rawValue == "device_unsupported")
    }

    @Test func helloReportsOnDeviceSttOnlyWhenAvailable() {
        #expect(SpeechCapability.helloCapabilities(SpeechCapability.choose(Self.probe())) == [.onDeviceStt])
        #expect(
            SpeechCapability.helloCapabilities(
                SpeechCapability.choose(Self.probe(transcriber: nil, dictation: nil)))
                == [])
        #expect(MicPermission.granted.wire == .granted)
        #expect(MicPermission.denied.wire == .denied)
        #expect(MicPermission.notDetermined.wire == .notDetermined)
    }

    /// "Never network": exactly two engines, both SpeechAnalyzer modules (the guardrail bans the rest).
    @Test func thereAreExactlyTwoEngines() {
        #expect(SpeechEngine.Kind.allCases == [.transcriber, .dictation])
    }
}
