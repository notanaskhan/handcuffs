import Darwin
import Dispatch
import Foundation
import Testing

@testable import HCAppCore

/// F107 test step 2 with a real process (offline; the F101 `/bin/sh` stand-in brain in a temp HOME, never the real
/// brain, never the real keychain): the real host and launcher put a canary key in the brain's environment, never
/// in argv; nothing the app side leaves behind holds it (R7, R8).
@Suite(.serialized) struct RealLauncherKeyTests {
    @Test func theBrainGetsTheKeyInItsEnvironmentOnly() throws {
        let home = try RealLauncherTests.Home(mode: "keyed")
        let canary = Canary.make()
        let keychain = FakeKeychain()
        keychain.put("handcuffs-anthropic", account: "testuser", canary)
        let keys = StoreKeySource(store: KeyStore(backend: keychain, account: "tester"))
        let queue = DispatchQueue(label: "test.host.f107")
        let location = home.spec.brain
        let replies = Counter()
        let host = queue.sync {
            SessionHost(
                queue: queue, launcher: RealSpawnLauncher(), group: RealGroupControl(),
                scheduler: DispatchScheduler(queue: queue), locate: { .success(location) },
                environment: ["HOME": home.dir, "HC_OPENAI_KEY": "the-apps-own-env-value"], keys: keys,
                onChange: { _ in })
        }
        queue.sync { host.start() }
        #expect(RealLauncherTests.wait(10) { home.read("argv") != nil && home.read("env") != nil })
        queue.sync { host.quit { _ in replies.add() } }
        #expect(RealLauncherTests.wait(5) { replies.value == 1 })

        let env = try #require(home.read("env")).split(separator: "\n").map(String.init)
        #expect(env.contains("HC_ANTHROPIC_KEY=\(canary)"))
        #expect(!env.contains { $0.contains("<redacted>") })  // R7: never the redacted strings
        #expect(!env.contains { $0.hasPrefix("HC_OPENAI_KEY=") })  // K2: never the app's own env
        #expect(home.read("argv") == "\(home.dir)/hc session")
        #expect(home.read("stderr") == "brain says hi")

        // Everything under the temp HOME except the stand-in's deliberate env dump (argv, stderr, pid, ps, ...).
        let names = try FileManager.default.contentsOfDirectory(atPath: home.dir).filter { $0 != "env" }
        #expect(names.contains("argv") && names.contains("stderr"))
        for name in names {
            let bytes = (try? Data(contentsOf: URL(fileURLWithPath: home.dir + "/" + name))) ?? Data()
            #expect(!String(decoding: bytes, as: UTF8.self).contains(canary), "\(name)")
        }
        let defaults = UserDefaults.standard.dictionaryRepresentation().values.map { "\($0)" }.joined()
        #expect(!defaults.contains(canary))
    }
}
