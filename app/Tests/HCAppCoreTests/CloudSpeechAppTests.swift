import Foundation
import Testing

@testable import HCAppCore

/// ADR 0088: cloud speech on the app side: routing.toml's `[stt] provider = "deepgram"`, `mode = "cloud"` adds the
/// Deepgram Keychain key to the brain's spawn and the menu's privacy line; `mic.speech` (app channel 1.16).
@Suite struct CloudSpeechAppTests {
    static let planner = "[planner]\nprovider = \"anthropic\"\nmodel = \"claude-sonnet-5-6\"\n"

    static func scan(_ text: String) -> RoutingScan.Planner? { RoutingScan.planner(Array(text.utf8)) }

    @Test func onlyCloudModeIsCloudSpeech() {
        #expect(
            Self.scan(Self.planner + "[stt]\nprovider = \"deepgram\"\nmode = \"cloud\"\n")?.cloudSpeech
                == true)
        #expect(Self.scan(Self.planner + "[stt]\nprovider = \"deepgram\"\n")?.cloudSpeech == false)
        #expect(Self.scan(Self.planner + "[stt]\nprovider = \"on_device\"\n")?.cloudSpeech == false)
        #expect(Self.scan(Self.planner)?.cloudSpeech == false)
        let custom = "[stt]\nprovider = \"deepgram\"\nmode = \"cloud\"\nkey_env = \"HC_DEEPGRAM_WORK\"\n"
        #expect(Self.scan(Self.planner + custom)?.cloudSpeech == false)  // a custom key name gets nothing
    }

    @Test func cloudSpeechLoadsTheDeepgramKeyAndShowsTheMenuLine() {
        let file = PeekResult.bytes(
            Array((Self.planner + "[stt]\nprovider = \"deepgram\"\nmode = \"cloud\"\n").utf8))
        let keys = KeyNarrowingTests.load(
            KeyNarrowingTests.keychain(), KeyNarrowingTests.resolver(saved: nil, file: file))
        #expect(keys.facts.cloudSpeech)
        let env = KeyNarrowingTests.env(keys)
        #expect(env["HC_DEEPGRAM_KEY"] != nil && env["HC_ANTHROPIC_KEY"] != nil)
        var snapshot = SessionHost.Snapshot(
            phase: .ready, mode: .rehearsal, agentName: nil, unexpectedLive: false)
        snapshot.cloudSpeech = keys.facts.cloudSpeech
        #expect(MenuModel(snapshot, build: "x").items.contains { $0.title == AppText.speechCloudMenu })
        snapshot.cloudSpeech = false
        #expect(!MenuModel(snapshot, build: "x").items.contains { $0.title == AppText.speechCloudMenu })
    }

    @Test func onDeviceLoadsNoDeepgramKey() {
        let file = PeekResult.bytes(Array((Self.planner + "[stt]\nprovider = \"deepgram\"\n").utf8))
        let keys = KeyNarrowingTests.load(
            KeyNarrowingTests.keychain(), KeyNarrowingTests.resolver(saved: nil, file: file))
        #expect(!keys.facts.cloudSpeech)
        #expect(KeyNarrowingTests.env(keys)["HC_DEEPGRAM_KEY"] == nil)
    }

    @Test func micSpeechDecodes() throws {
        let utt = "utt_K3m9Q2x7Z1b5N8c4V6d0"
        let line =
            #"{"body":{"echo":null,"id":"\#(utt)","reason":null,"speech":"cloud","state":"listening"},"type":"mic","v":1}"#
        guard case .mic(let mic) = try AppChannelCodec.decode(Data((line + "\n").utf8)) else {
            Issue.record("not a mic")
            return
        }
        #expect(mic.speech == .cloud)
        let finishing =
            #"{"body":{"echo":null,"id":"\#(utt)","reason":null,"speech":"cloud","state":"finishing"},"type":"mic","v":1}"#
        #expect(throws: AppChannelCodec.Invalid.self) {
            try AppChannelCodec.decode(Data((finishing + "\n").utf8))
        }
        let unknown =
            #"{"body":{"echo":null,"id":"\#(utt)","reason":null,"speech":"elsewhere","state":"listening"},"type":"mic","v":1}"#
        #expect(throws: AppChannelCodec.Invalid.self) {
            try AppChannelCodec.decode(Data((unknown + "\n").utf8))
        }
        let old =
            #"{"body":{"echo":null,"id":"\#(utt)","reason":null,"state":"listening"},"type":"mic","v":1}"#
        guard case .mic(let plain) = try AppChannelCodec.decode(Data((old + "\n").utf8)) else { return }
        #expect(plain.speech == nil)
    }

    @Test func theDisclosureShowsWheneverTheBrainWouldStream() {  // security pass
        let custom =
            Self.planner
            + "[stt]\nprovider = \"deepgram\"\nmode = \"cloud\"\nkey_env = \"HC_DEEPGRAM_WORK\"\n"
        #expect(RoutingScan.streamsSpeech(Array(custom.utf8)))
        #expect(Self.scan(custom)?.cloudSpeech == false)  // no Keychain key for a custom name
        let keys = KeyNarrowingTests.load(
            KeyNarrowingTests.keychain(),
            KeyNarrowingTests.resolver(saved: nil, file: .bytes(Array(custom.utf8))))
        #expect(keys.facts.cloudSpeech)
        #expect(KeyNarrowingTests.env(keys)["HC_DEEPGRAM_KEY"] == nil)
        #expect(!RoutingScan.streamsSpeech(Array((Self.planner + "[stt]\nprovider = \"deepgram\"\n").utf8)))
        #expect(AppText.speechCloudMenu.contains("asked not to keep"))
        #expect(AppText.speechCloudMenu.contains("contact names"))
    }

    @Test func theListeningCaptionMarksCloudSpeech() {
        let cloud = Caption(mic: .listening, heard: nil, hint: nil, now: 0, key: "K", cloud: true)
        let local = Caption(mic: .listening, heard: nil, hint: nil, now: 0, key: "K")
        let shown = [cloud?.text, cloud?.prompt].compactMap { $0 }.joined(separator: "\n")
        let plain = [local?.text, local?.prompt].compactMap { $0 }.joined(separator: "\n")
        #expect(shown.contains("\u{00B7} " + AppText.speechCloudMark))
        #expect(!plain.contains(AppText.speechCloudMark))
    }
}
