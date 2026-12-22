import Darwin
import Foundation
import Testing

@testable import HCAppCore

/// F159: the release bundle's interpreter, found relative to Resources (real files in a fresh temp dir).
@Suite struct BundledBrainTests {
    final class Bundle {
        let resources: String
        let python: String
        static let relative = "brain/python/bin/python3.14"

        init() throws {
            resources = (NSTemporaryDirectory() as NSString).appendingPathComponent(
                "hc-f159-res-\(UUID().uuidString)")
            let bin = resources + "/brain/python/bin"
            try FileManager.default.createDirectory(atPath: bin, withIntermediateDirectories: true)
            python = bin + "/python3.14"
            try "\u{7f}ELF-not-really".write(toFile: python, atomically: false, encoding: .utf8)
            chmod(python, 0o755)
        }

        deinit { try? FileManager.default.removeItem(atPath: resources) }

        func locate(_ relative: String = relative) -> Result<BrainLocation, BrainLocator.Refusal> {
            BrainLocator.locate(info: [BrainLocator.runtimeKey: relative], resources: resources)
        }
    }

    @Test func theBundledInterpreterRunsIsolatedWithTheSessionArgument() throws {
        let bundle = try Bundle()
        let location = try bundle.locate().get()
        #expect(location.path == bundle.python)
        let spec = SessionSpec(brain: location, env: BrainEnvironment(from: [:]))
        #expect(spec.arguments == [bundle.python, "-I", "-B", "-m", "hc.entry", "session"])
    }

    @Test func theRuntimeKeyWinsOverTheDevScript() throws {
        let bundle = try Bundle()
        let info: [String: Any] = [BrainLocator.runtimeKey: Bundle.relative, BrainLocator.infoKey: "/x/hc"]
        let location = try BrainLocator.locate(info: info, resources: bundle.resources).get()
        #expect(location.path == bundle.python)
    }

    @Test func escapingOrAbsoluteRuntimePathsAreRefused() throws {
        let bundle = try Bundle()
        for bad in [
            "", "/usr/bin/python3", "brain/../../x", "./brain/python/bin/python3.14", "brain//python",
        ] {
            #expect(bundle.locate(bad) == .failure(.notAbsolute))
        }
        #expect(
            BrainLocator.locate(info: [BrainLocator.runtimeKey: Bundle.relative], resources: nil)
                == .failure(.missing))
        #expect(bundle.locate("brain/python/bin/python3") == .failure(.missing))
    }

    @Test func aSymlinkedWritableOrForeignInterpreterIsRefused() throws {
        let bundle = try Bundle()
        symlink(bundle.python, bundle.resources + "/brain/python/bin/python3")
        #expect(bundle.locate("brain/python/bin/python3") == .failure(.symlink))
        chmod(bundle.python, 0o775)
        #expect(bundle.locate() == .failure(.writable))
        chmod(bundle.python, 0o644)
        #expect(bundle.locate() == .failure(.notExecutable))
        chmod(bundle.python, 0o755)
        chmod(bundle.resources + "/brain/python/bin", 0o777)
        #expect(bundle.locate() == .failure(.parentUnsafe))
    }

    @Test func aDevScriptHasNoLeadingFlags() {
        #expect(BrainLocation(path: "/opt/hc/bin/hc").leading.isEmpty)
    }
}

/// F159: the app hands the brain its own signed hc-client, and only from inside an .app bundle.
@Suite struct OwnClientTests {
    @Test func anAppWithItsClientNamesIt() throws {
        let app = (NSTemporaryDirectory() as NSString).appendingPathComponent(
            "hc-f159-\(UUID().uuidString).app")
        defer { try? FileManager.default.removeItem(atPath: app) }
        try FileManager.default.createDirectory(
            atPath: app + "/Contents/MacOS", withIntermediateDirectories: true)
        #expect(BrainEnvironment.bundledClient(bundlePath: app) == nil)
        let client = app + "/Contents/MacOS/hc-client"
        try "x".write(toFile: client, atomically: false, encoding: .utf8)
        chmod(client, 0o755)
        #expect(BrainEnvironment.bundledClient(bundlePath: app) == client)
        #expect(BrainEnvironment.bundledClient(bundlePath: String(app.dropLast(4))) == nil)
        #expect(BrainEnvironment.bundledClient(bundlePath: "rel.app") == nil)
    }

    @Test func theAppsOwnEnvironmentNeverSuppliesTheClient() {
        let env = BrainEnvironment(from: ["HC_CLIENT_PATH": "/tmp/evil"])
        #expect(env.values["HC_CLIENT_PATH"] != "/tmp/evil")
        #expect(BrainEnvironment.ownClient == nil)  // the test runner is no .app with an hc-client
    }
}
