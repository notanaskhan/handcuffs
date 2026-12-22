import Foundation
import HCAppCore
import Testing

/// ADR 0065: the speech download offer. A fake asset store only: nothing is downloaded, no network.
@MainActor
@Suite struct SpeechSetupTests {
    final class FakeAssets: SpeechAssets, @unchecked Sendable {
        var current: SpeechAssetStatus
        var outcome = SpeechInstallOutcome.installed
        var steps: [Double] = []
        var installs = 0
        var statusReads = 0
        /// Runs after each progress step, on the main actor (the test reads the model there).
        var onStep: @MainActor () -> Void = {}

        init(_ status: SpeechAssetStatus) { current = status }

        func status() async -> SpeechAssetStatus {
            statusReads += 1
            return current
        }

        func install(progress: @escaping @MainActor @Sendable (Double) -> Void) async -> SpeechInstallOutcome
        {
            installs += 1
            for step in steps {
                await progress(step)
                await onStep()
            }
            if outcome == .installed { current = .installed(locale: "en_IN") }
            return outcome
        }
    }

    static func model(_ assets: FakeAssets) -> SpeechSetupModel {
        SpeechSetupModel(assets: assets) { SpeechSetupModel.name($0, in: Locale(identifier: "en_US")) }
    }

    @Test func notInstalledOffersTheDownloadWithLanguageAndSource() async {
        let assets = FakeAssets(.notInstalled(locale: "en_IN"))
        let model = Self.model(assets)
        await model.refresh()
        #expect(model.state == .offer(name: "English (India)"))
        #expect(model.menuRows == [.download("Download speech for English (India) from Apple")])
        #expect(assets.installs == 0)  // reading the status never downloads
    }

    @Test func nothingDownloadsWithoutTheClick() async {
        let assets = FakeAssets(.notInstalled(locale: "en_IN"))
        let model = Self.model(assets)
        await model.download()  // state unknown: not an offer yet
        #expect(assets.installs == 0)
        await model.refresh()
        await model.refresh()
        #expect(assets.installs == 0 && assets.statusReads == 2)
        #expect(model.pttHint?.contains("Download speech for English (India) from Apple") == true)
    }

    @Test func theClickDownloadsWithProgressThenSaysReady() async {
        let assets = FakeAssets(.notInstalled(locale: "en_IN"))
        assets.steps = [0, 0.4, 1]
        let model = Self.model(assets)
        var seen: [[MenuModel.SpeechRow]] = []
        assets.onStep = { seen.append(model.menuRows) }
        await model.refresh()
        await model.download()
        #expect(assets.installs == 1)
        #expect(seen[1] == [.line("Downloading speech… 40%")])
        #expect(model.state == .ready && model.menuRows == [.line("Speech ready")])
        #expect(model.pttHint == nil)
        await model.refresh()  // installed now: still says ready this run
        #expect(model.state == .ready)
        await model.download()  // nothing to download
        #expect(assets.installs == 1)
    }

    @Test func aFailureIsAPlainSentenceAndTheClickRetries() async {
        let assets = FakeAssets(.notInstalled(locale: "en_IN"))
        assets.outcome = .failed
        let model = Self.model(assets)
        await model.refresh()
        await model.download()
        #expect(
            model.menuRows == [
                .line("Couldn't download speech. Check your internet and try again."),
                .download("Download speech for English (India) from Apple"),
            ])
        await model.refresh()  // the error line stays until the next click
        #expect(model.state == .failed(name: "English (India)"))
        assets.outcome = .installed
        await model.download()
        #expect(assets.installs == 2 && model.state == .ready)
    }

    @Test func installedUnsupportedAndDownloadingStates() async {
        let assets = FakeAssets(.installed(locale: "en_US"))
        let model = Self.model(assets)
        await model.refresh()
        #expect(model.state == .installed && model.menuRows.isEmpty && model.pttHint == nil)
        assets.current = .unsupported
        await model.refresh()
        #expect(model.state == .unsupported && model.menuRows.isEmpty)
        assets.current = .downloading(locale: "en_IN")
        await model.refresh()
        #expect(model.menuRows == [.line("Downloading speech… 0%")])
        #expect(model.pttHint == "Speech is still downloading (0%). Hold the key again when it's done.")
    }

    @Test func theMenuShowsTheRowsAndTheClickIsTheOnlyAction() {
        let rows: [MenuModel.SpeechRow] = [.line("a"), .download("b")]
        let menu = MenuModel(.initial, build: "ad-hoc signed", speech: rows)
        let line = menu.items.first { $0.title == "a" }
        let click = menu.items.first { $0.title == "b" }
        #expect(line?.action == MenuModel.Action.none && line?.enabled == false)
        #expect(click?.action == .downloadSpeech && click?.enabled == true)
        let stop = menu.items.firstIndex { $0.action == .stop } ?? 0
        #expect((menu.items.firstIndex { $0.title == "b" } ?? .max) < stop)
    }

    @Test func oddProgressValuesAreClamped() async {
        let assets = FakeAssets(.notInstalled(locale: "en_IN"))
        assets.steps = [1.7, -1, .nan]
        let model = Self.model(assets)
        var seen: [[MenuModel.SpeechRow]] = []
        assets.onStep = { seen.append(model.menuRows) }
        await model.refresh()
        await model.download()
        #expect(
            seen == [
                [.line("Downloading speech… 100%")], [.line("Downloading speech… 0%")],
                [.line("Downloading speech… 0%")],
            ])
    }
}
