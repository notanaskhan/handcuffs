import Foundation
import HCAudioTestSupport
import Testing

@testable import HCAudio

/// 2026-12-26: on-device hint words and the recognizer locale. Fakes only.
extension HCAudioTests {
    @Test func hintsPutNamesThenLabelsThenAppsAndDedupe() {
        let hints = SpeechHints.build(
            apps: ["Granola", "Safari", "granola", "Notes"], names: ["Anas", "anas", " Mia  "],
            labels: ["First name", "Safari", "Send"])
        #expect(hints.words == ["Anas", "Mia", "First name", "Safari", "Send", "Granola", "Notes"])
        #expect(hints.counts == SpeechHints.Counts(apps: 2, names: 2, labels: 3))
        #expect(hints.counts.total == hints.words.count)
    }

    @Test func hintsAreCappedPerSourceAndInTotal() {
        let names = (0..<40).map { "Name\($0)" }
        let labels = (0..<80).map { "Label\($0)" }
        let apps = (0..<200).map { "App\($0)" }
        let hints = SpeechHints.build(apps: apps, names: names, labels: labels)
        #expect(hints.words.count == SpeechHints.maxTotal)
        #expect(hints.counts.names == SpeechHints.maxNames)
        #expect(hints.counts.labels == SpeechHints.maxLabels)
        #expect(hints.counts.apps == SpeechHints.maxTotal - SpeechHints.maxNames - SpeechHints.maxLabels)
        #expect(SpeechHints.build(apps: apps, names: [], labels: []).words.count == SpeechHints.maxTotal)
    }

    @Test func hintsDropLongMultiWordControlAndEmptyEntries() {
        let hints = SpeechHints.build(
            apps: [
                String(repeating: "a", count: 41), "a b c d e", "line\nbreak", "", "   ", "1234", "Ok\u{7F}",
            ],
            names: [], labels: ["Save the draft now please", "Save draft now"])
        #expect(hints.words == ["Save draft now"])
        #expect(SpeechHints.clean("  Visual\tStudio   Code ") == "Visual Studio Code")
    }

    @Test func aListenStartGivesTheRecognizerTheHints() async {
        let rig = Rig()
        let reads = Box<Int>()
        rig.controller.setHintSource {
            reads.add(1)
            return ["Anas", "Granola"]
        }
        #expect(await rig.controller.begin() == .listening)
        #expect(rig.speech.hintsGiven == [["Anas", "Granola"]])
        #expect(reads.all.count == 1)
        rig.controller.refreshHints()  // the front app changed mid-utterance
        await eventually("fresh hints") { rig.speech.session?.hintsSet == [["Anas", "Granola"]] }
        rig.controller.cancel()
        await settle()
        rig.controller.refreshHints()  // idle: nothing to update
        await settle()
        #expect(rig.speech.session?.hintsSet.count == 1)
        #expect(reads.all.count == 2)
    }

    @Test func withoutAHintSourceTheRecognizerGetsNone() async {
        let rig = Rig()
        #expect(await rig.controller.begin() == .listening)
        #expect(rig.speech.hintsGiven == [[]])
        rig.controller.refreshHints()
        await settle()
        #expect(rig.speech.session?.hintsSet.isEmpty == true)
        rig.controller.cancel()
    }

    @Test func localeCandidatesPutPreferredLanguagesFirst() {
        let list = SpeechLocale.candidates(
            preferred: ["en-GB", "fr-FR", "en"], configured: Locale(identifier: "en_US"), region: "IN")
        #expect(list.map { $0.locale.identifier(.bcp47) } == ["en-GB", "fr-FR", "en-IN", "en-US"])
        #expect(list.map(\.source) == [.preferredFirst, .preferredOther, .preferredOther, .configured])
        let none = SpeechLocale.candidates(
            preferred: [], configured: Locale(identifier: "de_DE"), region: nil)
        #expect(none.map(\.source) == [.configured, .fallbackEnUS])
    }

    @Test func localePickPrefersAnInstalledModelThenTheFirstSupported() async {
        let candidates = SpeechLocale.candidates(
            preferred: ["en-IN", "xx-YY"], configured: Locale(identifier: "en_US"), region: "IN")
        let supported: (Locale) async -> Locale? = { $0.identifier(.bcp47) == "xx-YY" ? nil : $0 }
        let installedUS = await SpeechLocale.pick(
            candidates, supported: supported,
            assets: { $0.identifier(.bcp47) == "en-US" ? .installed : .supported })
        #expect(installedUS?.locale.identifier(.bcp47) == "en-US")
        #expect(installedUS?.source == .configured)
        let installedIN = await SpeechLocale.pick(
            candidates, supported: supported, assets: { _ in .installed })
        #expect(installedIN?.locale.identifier(.bcp47) == "en-IN" && installedIN?.source == .preferredFirst)
        let nothingInstalled = await SpeechLocale.pick(
            candidates, supported: supported, assets: { _ in .supported })
        #expect(nothingInstalled?.locale.identifier(.bcp47) == "en-IN")
        #expect(
            await SpeechLocale.pick(candidates, supported: { _ in nil }, assets: { _ in .installed }) == nil)
    }

    @Test func localeLogValuesAreClosed() {
        #expect(SpeechLocale.logID(Locale(identifier: "en_GB")) == "en-GB")
        #expect(SpeechLocale.logID(nil) == "none")
        #expect(SpeechLocale.regionMatches(Locale(identifier: "en_US"), region: "GB") == false)
        #expect(SpeechLocale.regionMatches(Locale(identifier: "en_GB"), region: "gb"))
        #expect(SpeechLocale.regionMatches(nil, region: "GB") == false)
    }
}
