import Darwin
import Foundation
import Testing

@testable import HCAppCore

/// F107 test step 2 (the env half), K1/K2/K4/K6, R6/R7, mutants 1/2/3/30/31.
@Suite struct KeyEnvTests {
    static let brain = BrainLocation(path: "/opt/hc/bin/hc")

    @Test func keysGoIntoTheEnvUnderTheirFixedNamesOnly() {
        let anthropic = Canary.make()
        let whisper = Canary.make()
        let app = [
            "HOME": "/Users/t", "LANG": "en_US.UTF-8", "PATH": "/evil", "DYLD_INSERT_LIBRARIES": "/x",
            "PYTHONPATH": "/y", "HC_ANTHROPIC_KEY": "from-the-apps-own-env",
            "HC_OPENAI_KEY": "also-not-copied",
        ]
        let env = BrainEnvironment(
            from: app, keys: Canary.keys([.anthropic: anthropic, .whisperCpp: whisper]))
        let spec = SessionSpec(brain: Self.brain, env: env)
        let seen = spawnedEnv(spec)
        #expect(
            Set(seen.keys) == [
                "HOME", "LANG", "HC_APP_FD", "HC_APP_STOP_FD", "HC_ANTHROPIC_KEY", "HC_WHISPER_CPP_KEY",
            ])
        #expect(seen["HC_ANTHROPIC_KEY"] == anthropic && seen["HC_WHISPER_CPP_KEY"] == whisper)
        #expect(spec.arguments == ["/opt/hc/bin/hc", "session"])
        #expect(!spec.arguments.joined().contains(anthropic))
    }

    @Test func noKeysMeansNoKeyNames() {
        let seen = spawnedEnv(SessionSpec(brain: Self.brain, env: BrainEnvironment(from: ["HOME": "/h"])))
        #expect(!seen.keys.contains { $0.hasSuffix("_KEY") })
        #expect(BrainEnvironment.keep == ["HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE"])  // K6: unchanged
    }

    @Test func stringsShowNamesWithTheValueRedacted() {
        let canary = Canary.make()
        let env = BrainEnvironment(from: ["HOME": "/h"], keys: Canary.keys([.openai: canary]))
        #expect(env.strings.contains("HC_OPENAI_KEY=<redacted>"))
        #expect(!env.strings.joined().contains(canary))
        #expect(spawnedEnv(SessionSpec(brain: Self.brain, env: env))["HC_OPENAI_KEY"] == canary)  // R7
    }

    @Test func noKeyTypeRendersItsValue() {
        let canary = Canary.make()
        let keys = Canary.keys([.anthropic: canary])
        let env = BrainEnvironment(from: ["HOME": "/h"], keys: keys)
        let spec = SessionSpec(brain: Self.brain, env: env)
        let subjects: [Any] = [Canary.key(canary), keys, env, spec, TreeFacts(spec: spec)]
        for subject in subjects {
            var dumped = ""
            dump(subject, to: &dumped)
            let texts = [String(describing: subject), String(reflecting: subject), "\(subject)", dumped]
            for text in texts { #expect(!text.contains(canary), "\(type(of: subject))") }
            #expect(!Self.mirrorHolds(subject, canary, depth: 8))
        }
    }

    @Test func withoutKeysDropsEveryKey() {  // mutant 30
        let env = BrainEnvironment(from: ["HOME": "/h"], keys: Canary.keys([.anthropic: Canary.make()]))
        let spec = SessionSpec(brain: Self.brain, env: env).withoutKeys()
        #expect(spec.env.keys == .empty)
        #expect(spec.env.values == env.values)
        #expect(!spawnedEnv(spec).keys.contains("HC_ANTHROPIC_KEY"))
    }

    @Test func keysCompareByValue() {
        let value = Canary.make()
        #expect(Canary.key(value) == Canary.key(value))
        #expect(Canary.key(value) != Canary.key(Canary.make()))
        #expect(Canary.key("abcdefgh") != Canary.key("abcdefghi"))
    }

    @Test func envpBuffersAreWipedBeforeTheyAreFreed() {  // mutant 14
        let count = 16
        let buffer = UnsafeMutablePointer<CChar>.allocate(capacity: count)
        defer { buffer.deallocate() }
        for index in 0..<count { buffer[index] = 0x41 }
        BrainEnvironment.wipe(buffer, count)
        #expect((0..<count).allSatisfy { buffer[$0] == 0 })
    }

    /// Mutant 14: `withEnvp` wipes every envp buffer, once, with its full size (NUL included), while it still
    /// holds its line (so before it is freed); the default wipe is `BrainEnvironment.wipe`.
    @Test func withEnvpWipesEveryBufferBeforeFreeingIt() {
        let canary = Canary.make()
        let env = BrainEnvironment(from: ["HOME": "/h", "LANG": "C"], keys: Canary.keys([.openai: canary]))
        var lines: [Int: String] = [:]
        var wiped: [(address: Int, count: Int, line: String)] = []
        env.withEnvp(
            wipe: { pointer, count in
                wiped.append((Int(bitPattern: pointer), count, String(cString: pointer)))
                BrainEnvironment.wipe(pointer, count)
            },
            { envp in
                #expect(envp.last! == nil)
                for case let pointer? in envp { lines[Int(bitPattern: pointer)] = String(cString: pointer) }
            })
        #expect(lines.count == 5)  // HOME, LANG, HC_APP_FD, HC_APP_STOP_FD, HC_OPENAI_KEY
        #expect(wiped.count == lines.count)
        #expect(Set(wiped.map(\.address)) == Set(lines.keys))
        for entry in wiped {
            #expect(entry.line == lines[entry.address])  // still intact: wiped before it was freed
            #expect(entry.count == entry.line.utf8.count + 1)  // the whole buffer, NUL included
        }
        #expect(wiped.contains { $0.line == "HC_OPENAI_KEY=" + canary })
    }

    static func mirrorHolds(_ subject: Any, _ needle: String, depth: Int) -> Bool {
        if depth == 0 { return false }
        if let text = subject as? String, text.contains(needle) { return true }
        if let bytes = subject as? [UInt8], String(decoding: bytes, as: UTF8.self).contains(needle) {
            return true
        }
        return Mirror(reflecting: subject).children.contains {
            mirrorHolds($0.value, needle, depth: depth - 1)
        }
    }
}
