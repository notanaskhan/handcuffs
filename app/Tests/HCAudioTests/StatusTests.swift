import Foundation
import HCAudio
import Testing

/// Statuses and spans carry fixed text only: nothing the user said can reach a log through them.
extension HCAudioTests {
    @Test func everyRefusalHasAFixedMessage() {
        let refusals: [ListenRefusal] = [
            .stopped, .privateModeInvalid, .busy, .microphoneDenied, .microphoneNotDetermined,
            .sttUnavailable(.assetsNotInstalled), .sttUnavailable(.assetsDownloading),
            .sttUnavailable(.localeUnsupported), .sttUnavailable(.deviceUnsupported), .speechFailed(code: 1),
            .audioFailed(code: 2),
        ]
        for refusal in refusals {
            #expect(!refusal.message.isEmpty, "\(refusal)")
        }
        #expect(
            ListenRefusal.sttUnavailable(.assetsNotInstalled).message
                == "On-device speech recognition isn't installed for this language yet.")
    }

    /// Walks a value's stored properties; any String other than the allowed names is a leak path.
    private static func strings(in value: Any, path: String = "") -> [String] {
        var found: [String] = []
        for child in Mirror(reflecting: value).children {
            let name = path + "." + (child.label ?? "?")
            if child.value is String { found.append(name) }
            found += strings(in: child.value, path: name)
        }
        return found
    }

    /// F094 Rev 2 item 4: no level, floor or dB field and no collection (a trace of levels) anywhere inside.
    private static func levelLeaks(in value: Any, path: String = "") -> [String] {
        var found: [String] = []
        for child in Mirror(reflecting: value).children {
            let label = child.label ?? "?"
            let name = path + "." + label
            let lower = label.lowercased()
            if ["level", "floor", "db"].contains(where: { lower.contains($0) }) { found.append(name) }
            let style = Mirror(reflecting: child.value).displayStyle
            if style == .collection || style == .dictionary || style == .set { found.append(name) }
            found += levelLeaks(in: child.value, path: name)
        }
        return found
    }

    @Test func spansAndStatusesHoldNoFreeText() {
        let span = ListenSpan(
            utteranceId: "utt_1", startUs: 1, firstPartialUs: 2, tailUs: 3, audioUs: 4, partialsSent: 5,
            partialsDropped: 6, sendFailures: 7, resultsIgnored: 8, outcome: .finalSent, speechEndUs: 9,
            sttTailUs: 10, speechUs: 11, earlyFinalizations: 12, earlyFinalizeFailures: 13, endpointed: true)
        #expect(Self.strings(in: span) == [".utteranceId"])
        #expect(Self.levelLeaks(in: span).isEmpty, "\(Self.levelLeaks(in: span))")
        let statuses: [ListenStatus] = [
            .listening, .finishing, .finished, .cancelled, .stopped, .timedOut, .maxDuration, .endpointed,
            .speechFailed(code: 1), .audioFailed(code: 2), .refused(.sttUnavailable(.deviceUnsupported)),
        ]
        for status in statuses {
            #expect(Self.strings(in: status).isEmpty, "\(status)")
            #expect(Self.levelLeaks(in: status).isEmpty, "\(status)")
        }
    }
}
