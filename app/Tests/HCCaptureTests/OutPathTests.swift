import Darwin
import Foundation
import Testing

@testable import hc_capture_check

/// Security review LOW 1: `snap --out` can't escape through a symlink anywhere in the path
/// (O_NOFOLLOW_ANY, open(2): "do not follow symlinks in the entire path").
extension HCCaptureTests {
    private static func scratch() throws -> (root: URL, fd: Int32) {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(
            "hc-f074-out-\(UUID().uuidString)")
        let files = FileManager.default
        try files.createDirectory(at: root.appendingPathComponent("real"), withIntermediateDirectories: true)
        try files.createDirectory(
            at: root.appendingPathComponent("elsewhere"), withIntermediateDirectories: true)
        try files.createSymbolicLink(
            atPath: root.appendingPathComponent("link").path, withDestinationPath: "elsewhere")
        try files.createSymbolicLink(
            atPath: root.appendingPathComponent("real/file-link.jpg").path,
            withDestinationPath: "../elsewhere/x.jpg")
        let fd = open(root.path, O_RDONLY | O_DIRECTORY)
        #expect(fd >= 0)
        return (root, fd)
    }

    @Test func outPathThroughASymlinkedDirectoryIsRefused() throws {
        let (root, dir) = try Self.scratch()
        defer {
            close(dir)
            try? FileManager.default.removeItem(at: root)
        }
        #expect(OutPath.isAllowed("link/a.jpg"))  // fine as text; the open itself must refuse it
        #expect(OutPath.create("link/a.jpg", in: dir) == nil)
        #expect(!FileManager.default.fileExists(atPath: root.appendingPathComponent("elsewhere/a.jpg").path))
        #expect(OutPath.create("real/file-link.jpg", in: dir) == nil)
        #expect(!FileManager.default.fileExists(atPath: root.appendingPathComponent("elsewhere/x.jpg").path))
    }

    @Test func outPathCreatesANewPrivateFileOnce() throws {
        let (root, dir) = try Self.scratch()
        defer {
            close(dir)
            try? FileManager.default.removeItem(at: root)
        }
        let fd = try #require(OutPath.create("real/a.jpg", in: dir))
        close(fd)
        let attributes = try FileManager.default.attributesOfItem(
            atPath: root.appendingPathComponent("real/a.jpg").path)
        #expect((attributes[.posixPermissions] as? Int) == 0o600)
        #expect(OutPath.create("real/a.jpg", in: dir) == nil)  // O_EXCL
        #expect(OutPath.create("../a.jpg", in: dir) == nil)  // the text rule still applies
    }
}
