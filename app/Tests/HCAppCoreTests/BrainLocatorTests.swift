import Darwin
import Foundation
import Testing

@testable import HCAppCore

/// F101 Rev 2 R11: the brain path checks, on real files in a fresh temp dir (no env override exists).
@Suite struct BrainLocatorTests {
    final class Layout {
        let root: String
        let bin: String
        let brain: String
        let python: String

        /// `root/venv/bin/hc` with `#!root/venv/bin/python`, a symlink to `root/store/python3` (uv's layout).
        init(shebang: String? = nil) throws {
            root = (NSTemporaryDirectory() as NSString).appendingPathComponent(
                "hc-f101-loc-\(UUID().uuidString)")
            bin = root + "/venv/bin"
            try FileManager.default.createDirectory(atPath: bin, withIntermediateDirectories: true)
            try FileManager.default.createDirectory(
                atPath: root + "/store", withIntermediateDirectories: true)
            python = root + "/store/python3"
            try "#!/bin/sh\n".write(toFile: python, atomically: false, encoding: .utf8)
            chmod(python, 0o755)
            symlink(python, bin + "/python")
            brain = bin + "/hc"
            try "\(shebang ?? "#!" + bin + "/python")\nimport hc\n".write(
                toFile: brain, atomically: false, encoding: .utf8)
            chmod(brain, 0o755)
            for dir in [root, root + "/venv", bin, root + "/store"] { chmod(dir, 0o755) }
        }

        deinit { try? FileManager.default.removeItem(atPath: root) }

        func check() -> Result<BrainLocation, BrainLocator.Refusal> { BrainLocator.check(path: brain) }
    }

    @Test func anHonestLayoutIsAccepted() throws {
        let layout = try Layout()
        #expect(try layout.check().get().path == layout.brain)
        #expect(throws: Never.self) {
            try BrainLocator.locate(info: ["HCBrainExecutable": layout.brain]).get()
        }
    }

    @Test func missingOrRelativeIsRefused() {
        #expect(BrainLocator.locate(info: [:]) == .failure(.missing))
        #expect(BrainLocator.check(path: "venv/bin/hc") == .failure(.notAbsolute))
        #expect(BrainLocator.check(path: "/nonexistent/hc-f101") == .failure(.missing))
    }

    @Test func aGroupWritableParentIsRefused() throws {
        let layout = try Layout()
        chmod(layout.bin, 0o775)
        #expect(layout.check() == .failure(.parentUnsafe))
    }

    @Test func aWritableOrNonExecutableBrainIsRefused() throws {
        let layout = try Layout()
        chmod(layout.brain, 0o757)
        #expect(layout.check() == .failure(.writable))
        chmod(layout.brain, 0o644)
        #expect(layout.check() == .failure(.notExecutable))
    }

    @Test func theBrainItselfMustNotBeASymlink() throws {
        let layout = try Layout()
        let link = layout.bin + "/hc-link"
        symlink(layout.brain, link)
        #expect(BrainLocator.check(path: link) == .failure(.symlink))
    }

    @Test func aShebangSymlinkIntoAGroupWritableDirIsRefused() throws {
        let layout = try Layout()
        chmod(layout.root + "/store", 0o777)
        #expect(layout.check() == .failure(.interpreterUnsafe))
    }

    @Test(arguments: ["#!python3", "import hc", "#! ", "#!" + String(repeating: "/x", count: 300)])
    func aMissingRelativeOrOverlongShebangIsRefused(_ line: String) throws {
        let layout = try Layout(shebang: line)
        #expect(layout.check() == .failure(.shebang))
    }
}
