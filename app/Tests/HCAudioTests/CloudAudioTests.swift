import Foundation
import HCAudioTestSupport
import HCProtocol
import Testing

@testable import HCAudio

/// ADR 0088: an utterance's audio for cloud speech: held until voice detection hears speech, then 300 ms of
/// pre-roll and 80 ms frames; the rest and the end at the commit; nothing without speech, without the brain's
/// `stream`, or in Private mode. Fakes only; nothing here opens a connection.
extension HCAudioTests {
    static func frames(_ events: [CloudAudioEvent]) -> [Data] {
        events.compactMap { if case .frame(_, _, let pcm) = $0 { return pcm } else { return nil } }
    }

    @Test func theTapSendsPrerollThenFramesThenTheEnd() {
        let box = Box<CloudAudioEvent>()
        var tap = CloudAudioTap(utteranceId: "utt_a", emit: { box.add($0) })
        tap.push(Array(repeating: 1, count: 8_000), speech: false)  // 500 ms of quiet: only 300 ms is kept
        #expect(box.all.isEmpty)
        tap.push(Array(repeating: 2, count: 1_600), speech: true)  // 100 ms of speech
        #expect(box.all.first == .begin(utteranceId: "utt_a"))
        let sent = Self.frames(box.all)
        // 4800 pre-roll + 1600 = 6400 samples: five whole 80 ms frames, nothing left over
        #expect(sent.count == 5 && sent.allSatisfy { $0.count == 2_560 })
        #expect(sent[0].prefix(2) == Data([1, 0]))
        tap.push(Array(repeating: 3, count: 100), speech: false)
        tap.finish()
        tap.finish()
        let all = box.all
        #expect(all.last == .end(utteranceId: "utt_a"))
        #expect(Self.frames(all).last?.count == 200)  // the partial frame, before the end
        #expect(all.filter { if case .end = $0 { true } else { false } }.count == 1)
        tap.push([4], speech: true)
        #expect(box.all.count == all.count)  // nothing after the end
    }

    @Test func noSpeechSendsNothing() {
        let box = Box<CloudAudioEvent>()
        var tap = CloudAudioTap(utteranceId: "utt_a", emit: { box.add($0) })
        tap.push(Array(repeating: 1, count: 16_000), speech: false)
        tap.finish()
        #expect(box.all.isEmpty)
    }

    @Test func resamplingHalvesAndClamps() {
        let out = CloudAudioTap.resample([0, 0.5, 1, 2, -2, -1], from: 32_000)
        #expect(out.count == 3)
        #expect(out[0] == 0 && out[1] == Int16.max && out[2] == -Int16.max)
        #expect(CloudAudioTap.resample([], from: 16_000).isEmpty)
        #expect(CloudAudioTap.bytes([0x0102, -1]) == Data([0x02, 0x01, 0xFF, 0xFF]))
    }

    @Test func aStreamedUtteranceSendsItsSpeechAndEndsAtTheCommit() async {
        let rig = Rig()
        let box = Box<CloudAudioEvent>()
        rig.controller.setCloudSink { box.add($0) }
        #expect(await rig.controller.begin(id: "utt_cloudA1", stream: true) == .listening)
        rig.audio.deliver(ms: 100, level: -80, tag: 1)  // quiet: held as pre-roll
        #expect(box.all.isEmpty)
        for _ in 0..<5 { rig.audio.deliver(ms: 100, level: -20, tag: 2) }  // speech
        #expect(box.all.first == .begin(utteranceId: "utt_cloudA1"))
        rig.controller.end()
        await eventually("the end") { box.all.last == .end(utteranceId: "utt_cloudA1") }
        let bytes = Self.frames(box.all).reduce(0) { $0 + $1.count }
        #expect(bytes == (1_600 + 8_000) * 2)  // 100 ms of pre-roll and 500 ms of speech
    }

    @Test func withoutStreamOrInPrivateModeNothingIsTapped() async {
        let rig = Rig()
        let box = Box<CloudAudioEvent>()
        rig.controller.setCloudSink { box.add($0) }
        #expect(await rig.controller.begin(id: "utt_cloudB1", stream: false) == .listening)
        for _ in 0..<5 { rig.audio.deliver(ms: 100, level: -20) }
        rig.controller.end()
        await settle()
        #expect(box.all.isEmpty)

        let privateRig = Rig()
        privateRig.privacy = .app("com.example.private")
        let privateBox = Box<CloudAudioEvent>()
        privateRig.controller.setCloudSink { privateBox.add($0) }
        _ = await privateRig.controller.begin(id: "utt_cloudB2", stream: true)
        for _ in 0..<5 { privateRig.audio.deliver(ms: 100, level: -20) }
        privateRig.controller.cancel()
        await settle()
        #expect(privateBox.all.isEmpty)
    }

    @Test func aCancelAbortsInsteadOfEnding() async {  // security pass H1
        let rig = Rig()
        let box = Box<CloudAudioEvent>()
        rig.controller.setCloudSink { box.add($0) }
        #expect(await rig.controller.begin(id: "utt_cloudC1", stream: true) == .listening)
        for _ in 0..<5 { rig.audio.deliver(ms: 100, level: -20) }
        rig.controller.cancel()
        await eventually("the abort") { box.all.last == .abort(utteranceId: "utt_cloudC1") }
        #expect(!box.all.contains(.end(utteranceId: "utt_cloudC1")))
        var tap = CloudAudioTap(utteranceId: "utt_x", emit: { box.add($0) })
        tap.abandon()  // nothing heard yet: no abort either
        #expect(box.all.last == .abort(utteranceId: "utt_cloudC1"))
    }
}
