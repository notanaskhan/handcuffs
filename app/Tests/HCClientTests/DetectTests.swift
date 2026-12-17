import Foundation
import HCAccess
import HCAccessTestSupport
import Testing

@testable import HCClient

/// F065 contract "Detection": read-only, by the Electron framework directory, with path checks first.
extension HCClientTests {
    @Test func theFrameworkDirectoryMakesAnAppElectron() {
        let fs = FakeBundleFS(electron: ["/Applications/X.app"])
        #expect(ElectronDetect.isElectron(bundlePath: "/Applications/X.app", fs: fs))
        #expect(!ElectronDetect.isElectron(bundlePath: "/Applications/Y.app", fs: fs))
        #expect(
            fs.calls == [
                "/Applications/X.app" + ElectronDetect.marker, "/Applications/Y.app" + ElectronDetect.marker,
            ])
    }

    @Test func theRealCheckNeedsADirectoryNotAFile() throws {
        let dir = TempDir()
        let app = dir.path + "/Real.app"
        try FileManager.default.createDirectory(
            atPath: app + "/Contents/Frameworks", withIntermediateDirectories: true)
        #expect(!ElectronDetect.isElectron(bundlePath: app, fs: RealBundleFS()))
        FileManager.default.createFile(atPath: app + ElectronDetect.marker, contents: Data())
        #expect(!ElectronDetect.isElectron(bundlePath: app, fs: RealBundleFS()))
        try FileManager.default.removeItem(atPath: app + ElectronDetect.marker)
        try FileManager.default.createDirectory(
            atPath: app + ElectronDetect.marker, withIntermediateDirectories: true)
        #expect(ElectronDetect.isElectron(bundlePath: app, fs: RealBundleFS()))
    }

    @Test(arguments: [
        nil, "Applications/X.app", "/Applications/../X.app", "/Applications/X", "/Applications/X.app/..",
        "/A\u{0}B.app", "/" + String(repeating: "a", count: 1021) + ".app",
    ])
    func anUnusablePathIsNotElectronAndTouchesNothing(_ path: String?) {
        let fs = FakeBundleFS(electron: Set([path].compactMap { $0 }))
        #expect(!ElectronDetect.isElectron(bundlePath: path, fs: fs))
        #expect(fs.calls.isEmpty)
    }

    @Test func aLaunchIsDetectedOnceAndANewLaunchAgain() throws {
        let rig = ProbeRig(.rich)
        _ = try rig.capability(at: 0)
        _ = try rig.capability(at: 1)
        #expect(rig.fs.calls.count == 1)
        rig.workspace.apps[0].launchDate = editorLaunch + 1
        _ = try rig.capability(at: 2)
        #expect(rig.fs.calls.count == 2)
    }
}
