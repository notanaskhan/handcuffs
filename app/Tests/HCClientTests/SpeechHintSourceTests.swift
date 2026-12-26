import Foundation
import HCAccess
import HCAudio
import Testing

@testable import HCClient

/// 2026-12-26: the on-device recognizer's hints from the app catalog, Contacts (only when already granted) and
/// the front app's map. Fakes only; no Contacts, no AX.
@Suite struct SpeechHintSourceTests {
    final class Counter: @unchecked Sendable {
        private let lock = NSLock()
        private var value = 0
        var count: Int { lock.withLock { value } }
        func bump() { lock.withLock { value += 1 } }
    }

    final class Recorder<T: Sendable>: @unchecked Sendable {
        private let lock = NSLock()
        private var items: [T] = []
        var all: [T] { lock.withLock { items } }
        func add(_ item: T) { lock.withLock { items.append(item) } }
    }

    static func element(_ id: Int, _ label: String?, inferred: Bool = false, secure: Bool = false)
        -> MapElement
    {
        MapElement(
            id: id, role: "AXButton", subrole: nil, label: label, labelIsInferred: inferred,
            frame: AXRect(x: 0, y: 0, width: 10, height: 10), enabled: true, focused: false, selected: nil,
            expanded: nil, canPress: true, isSensitive: secure, window: 0, node: node(id))
    }

    static func snapshot(_ elements: [MapElement]) -> MapSnapshot {
        MapSnapshot(
            pid: 42, version: 1, fingerprint: 0, controlsFingerprint: 0, elements: elements,
            readiness: .ready,
            url: nil, title: nil, visible: nil, area: nil, stale: false, truncated: false, ms: 0, text: nil,
            boxes: false)
    }

    @Test func theHintsJoinNamesMapLabelsAndApps() {
        let terms = KeytermSource(apps: { ["Granola", "Safari"] }, names: { _ in ["Anas"] })
        _ = terms.parts()
        terms.settle()
        let map = Self.snapshot([
            Self.element(1, "First name"), Self.element(2, "Password", secure: true),
            Self.element(3, "guessed", inferred: true), Self.element(4, nil), Self.element(5, "Granola"),
        ])
        let source = SpeechHintSource(terms: { terms.parts() }, labels: { SpeechHintSource.labels(map) })
        #expect(source.current() == ["Anas", "First name", "Granola", "Housefly", "Safari"])  // + the name
        #expect(SpeechHintSource.labels(nil).isEmpty)
    }

    /// Seam review M(e): page labels that name a send, payment, delete or transfer never become hints, and
    /// only one- or two-word labels do.
    @Test func effectfulOrLongPageLabelsAreNoHints() {
        let map = Self.snapshot([
            Self.element(1, "Inbox"), Self.element(2, "Send"), Self.element(3, "Pay now"),
            Self.element(4, "Delete account"), Self.element(5, "Transfer money"), Self.element(6, "Jane Doe"),
            Self.element(7, "Read the full terms of service"), Self.element(8, "Place order"),
            Self.element(9, "Buy"), Self.element(10, "Sent mail"), Self.element(11, "Remove"),
        ])
        #expect(SpeechHintSource.labels(map) == ["Inbox", "Jane Doe", "Sent mail"])
    }

    /// Seam review M(b): no labels from a private window.
    @Test func noLabelsFromAPrivateWindow() {
        let store = MapStore(reader: mapReader(MapReaderTests().scene()), nowMs: { 0 }, schedules: false)
        _ = store.build(pid: 42, text: nil, boxes: false)
        let open = SpeechHintWiring.frontLabels(
            store: store, front: { 42 }, privateOn: { false }, privateWindow: { _ in false })
        #expect(open().contains("Continue"))
        let shut = SpeechHintWiring.frontLabels(
            store: store, front: { 42 }, privateOn: { false }, privateWindow: { _ in true })
        #expect(shut().isEmpty)
    }

    @Test func contactsNotGrantedMeansNoNamesAndNoContactsRead() {
        let reads = Counter()
        let terms = KeytermSource(
            apps: { ["Notes"] },
            names: { _ in
                reads.bump()
                return ["Sam"]
            }, contactsAllowed: { false })
        _ = terms.parts()
        terms.settle()
        let source = SpeechHintSource(terms: { terms.parts() }, labels: { [] })
        #expect(source.current() == ["Housefly", "Notes"])
        #expect(reads.count == 0)  // the store is never asked (it would be the only path to a prompt)
    }

    @Test func countsAreReportedOnlyWhenTheyChangeAndCarryNoWords() {
        let labels = Recorder<String>()
        labels.add("Compose")
        let counts = Recorder<SpeechHints.Counts>()
        let source = SpeechHintSource(
            terms: { (apps: ["Granola"], names: ["Anas"]) }, labels: { labels.all },
            onCounts: { counts.add($0) })
        _ = source.current()
        _ = source.current()
        #expect(counts.all == [SpeechHints.Counts(apps: 2, names: 1, labels: 1)])
        labels.add("Send")
        _ = source.current()
        #expect(counts.all.count == 2)
        let line = ClientEventLog.speechHintsLine(counts.all[1], tsNs: 7)
        #expect(
            line
                == "{\"apps\":2,\"event\":\"speech_hints\",\"labels\":2,\"names\":1,\"total\":5,\"ts_ns\":7,\"v\":1}\n"
        )
        for word in ["Granola", "Anas", "Compose", "Send"] { #expect(!line.contains(word)) }
    }

    @Test func theLocaleLineIsClosedValues() {
        let probe = SpeechProbe(
            transcriberAvailable: true, transcriberLocale: Locale(identifier: "en_US"),
            transcriberAssets: .installed,
            dictationLocale: Locale(identifier: "en_GB"), dictationAssets: .supported,
            transcriberLocaleSource: .configured)
        let line = ClientEventLog.speechLocaleLine(probe, region: "GB", tsNs: 3)
        #expect(
            line
                == "{\"assets\":\"installed\",\"dictation\":\"en-GB\",\"event\":\"speech_locale\","
                + "\"locale\":\"en-US\",\"region_match\":false,\"source\":\"configured\",\"ts_ns\":3,\"v\":1}\n"
        )
    }

    @Test func lateLabelsAreEmptyUntilBound() {
        let late = LateLabels()
        #expect(late.current().isEmpty)
        late.set { ["Inbox"] }
        #expect(late.current() == ["Inbox"])
    }
}

extension SpeechHintSourceTests {
    @Test func theFrontWatchFiresOnlyOnAChangeWithinOneUtterance() {
        var watch = FrontWatch()
        let steps: [(Bool, Int32?)] = [
            (true, 10), (true, 10), (true, nil), (true, 11), (false, nil), (true, 12),
        ]
        let fired = steps.map { watch.step(listening: $0.0, front: $0.1) }
        // the first read only remembers; unknown is no change; idle forgets
        #expect(fired == [false, false, false, true, false, false])
    }

    @Test func frontLabelsAreEmptyInPrivateModeOrWithoutAFrontApp() {
        let none = SpeechHintWiring.frontLabels(
            store: nil, front: { 1 }, privateOn: { false }, privateWindow: { _ in false })
        #expect(none().isEmpty)
        let privateOn = SpeechHintWiring.frontLabels(
            store: nil, front: { 1 }, privateOn: { true }, privateWindow: { _ in false })
        #expect(privateOn().isEmpty)
    }
}

extension SpeechHintSourceTests {
    /// A client that starts and stops without listening writes no event log record (ClientProcessTests'
    /// SIGTERM rule): the startup probe's locale facts are told only at the first `listen{start}`, once.
    @Test func theLocaleFactsWaitForTheFirstListenStart() async {
        let rig = VoiceWiringTests.Rig()
        let told = Recorder<SpeechProbe>()
        rig.wiring.observeProbe { told.add($0) }
        rig.wiring.startProbe()
        await VoiceWiringTests.until { rig.wiring.capabilities == [.onDeviceStt] }
        try? await Task.sleep(for: .milliseconds(10))
        #expect(told.all.isEmpty)
        rig.listen(.start)
        #expect(told.all.count == 1)
        rig.listen(.cancel)
        rig.listen(.start, "utt_second")
        #expect(told.all.count == 1)
        rig.wiring.close()
    }

    /// A start before the probe finishes: the facts are told when it does.
    @Test func aStartBeforeTheProbeTellsTheFactsWhenItFinishes() async {
        let rig = VoiceWiringTests.Rig()
        let told = Recorder<SpeechProbe>()
        rig.wiring.observeProbe { told.add($0) }
        rig.listen(.start)
        #expect(told.all.isEmpty)
        rig.wiring.startProbe()
        await VoiceWiringTests.until { told.all.count == 1 }
        rig.wiring.close()
    }
}
