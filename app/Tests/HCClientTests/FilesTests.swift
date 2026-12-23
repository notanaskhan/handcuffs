import CoreGraphics
import Foundation
import HCProtocol
import Testing

@testable import HCClient

/// file-tools (ADR 0079): confinement and the file effects on a temp folder only (a fake home, a fake Trash;
/// no real Finder, no real screen).
final class FileRig: @unchecked Sendable {
    let home: String
    let outside: String
    let trashDir: String
    var revealed: [URL] = []
    var opened: [URL] = []
    var zipped: [(String, String)] = []

    init() throws {
        let base = FileManager.default.temporaryDirectory.appendingPathComponent(
            "hc-files-\(UUID().uuidString)")
        try FileManager.default.createDirectory(atPath: base.path, withIntermediateDirectories: true)
        let real = FileConfine.realpath(base.path)!
        home = real + "/home"
        outside = real + "/outside"
        trashDir = real + "/trash"
        for dir in [
            home, outside, trashDir, home + "/Downloads", home + "/Documents", home + "/Library",
            home + "/.ssh", home + "/Applications/handcuffs.app",
        ] {
            try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        }
    }

    deinit { try? FileManager.default.removeItem(atPath: (home as NSString).deletingLastPathComponent) }

    @discardableResult
    func file(_ rel: String, _ text: String = "x") -> String {
        let path = home + "/" + rel
        FileManager.default.createFile(atPath: path, contents: Data(text.utf8))
        return path
    }

    var confine: FileConfine { FileConfine(home: home, forbidden: [home + "/Applications/handcuffs.app"]) }

    var tools: FileTools {
        let trash = trashDir
        return FileTools(
            confine: confine,
            world: FileWorld(
                reveal: { [self] in
                    revealed.append($0)
                    return true
                },
                open: { [self] in
                    opened.append($0)
                    return true
                },
                zip: { [self] in
                    zipped.append(($0, $1))
                    return FileManager.default.createFile(atPath: $1, contents: Data())
                },
                trash: { url in
                    let dest = trash + "/" + url.lastPathComponent
                    return (try? FileManager.default.moveItem(atPath: url.path, toPath: dest)) != nil
                        ? dest : nil
                },
                now: { Date(timeIntervalSince1970: 1_800_000_000) }))
    }

    func exists(_ path: String) -> Bool { FileManager.default.fileExists(atPath: path) }
}

let judged1 = FileJudged(count: 1, overwrite: false, runnable: false)

struct FileConfineTests {
    @Test func pathsInsideHomeResolve() throws {
        let rig = try FileRig()
        rig.file("Downloads/a.pdf")
        let c = rig.confine
        #expect(c.resolve("~/Downloads/a.pdf", mustExist: true) == .success(rig.home + "/Downloads/a.pdf"))
        #expect(c.resolve("Downloads/a.pdf", mustExist: true) == .success(rig.home + "/Downloads/a.pdf"))
        #expect(
            c.resolve(rig.home + "/Downloads/a.pdf", mustExist: true)
                == .success(rig.home + "/Downloads/a.pdf"))
        #expect(
            c.resolve("~/Downloads/new.txt", mustExist: false) == .success(rig.home + "/Downloads/new.txt"))
        #expect(c.resolve("~/Downloads/new.txt", mustExist: true) == .failure(.notFound))
        #expect(c.resolve("~", mustExist: true, allowHome: true) == .success(rig.home))
        #expect(c.resolve("~", mustExist: true) == .failure(.offLimits))
    }

    @Test(arguments: [
        "~/.ssh", "~/.ssh/id_rsa", "~/Library", "~/Library/Mail", "~/LIBRARY/x", "/etc/passwd",
        "/Applications",
        "~root/x", "~/../outside", "~/Downloads/../../outside", "~/Applications/handcuffs.app",
        "~/Applications/handcuffs.app/Contents", "~/Downloads/.hidden", "~/a\nb", "",
    ])
    func offLimitsPathsAreRefused(_ raw: String) throws {
        let rig = try FileRig()
        #expect(rig.confine.resolve(raw, mustExist: false, allowHome: true) == .failure(.offLimits), "\(raw)")
    }

    @Test func aSymlinkOutOfHomeIsRefusedAndOneInsideResolvesToItsTarget() throws {
        let rig = try FileRig()
        let fm = FileManager.default
        try fm.createSymbolicLink(atPath: rig.home + "/Downloads/out", withDestinationPath: rig.outside)
        try fm.createSymbolicLink(
            atPath: rig.home + "/Downloads/keys", withDestinationPath: rig.home + "/.ssh")
        try fm.createSymbolicLink(
            atPath: rig.home + "/Downloads/docs", withDestinationPath: rig.home + "/Documents")
        try fm.createSymbolicLink(
            atPath: rig.home + "/Downloads/dangling", withDestinationPath: rig.outside + "/x")
        let c = rig.confine
        #expect(c.resolve("~/Downloads/out", mustExist: true) == .failure(.offLimits))
        #expect(c.resolve("~/Downloads/out/new.txt", mustExist: false) == .failure(.offLimits))
        #expect(c.resolve("~/Downloads/keys", mustExist: true) == .failure(.offLimits))
        #expect(c.resolve("~/Downloads/docs", mustExist: true) == .success(rig.home + "/Documents"))
        #expect(c.resolve("~/Downloads/dangling", mustExist: false) == .failure(.offLimits))
    }
}

struct FileToolsTests {
    func args(
        _ op: FileOp, _ paths: [String], dest: String? = nil, name: String? = nil,
        judged: FileJudged? = judged1
    ) -> FileArgs {
        FileArgs(
            op: op, paths: paths, dest: dest, name: name, window: nil, judged: op == .stat ? nil : judged)
    }

    @Test func statCountsTheItemsAndNamesTheFolder() throws {
        let rig = try FileRig()
        rig.file("Downloads/a.dmg")
        rig.file("Downloads/notes.txt")
        rig.file("Documents/notes.txt")
        let got = rig.tools.run(args(.stat, ["~/Downloads/a.dmg", "~/Downloads/notes.txt"]), held: { nil })
        #expect(
            got
                == .success(
                    FileOutcome(
                        facts: FileFacts(
                            count: 2, folder: "Downloads", overwrite: false,
                            runnable: true))))
        let move = rig.tools.run(args(.stat, ["~/Downloads/notes.txt"], dest: "~/Documents"), held: { nil })
        #expect((try? move.get())?.facts?.overwrite == true)
        #expect(rig.tools.run(args(.stat, ["~/Downloads/missing"]), held: { nil }) == .failure(.notFound))
        #expect(rig.tools.run(args(.stat, ["~/.ssh"]), held: { nil }) == .failure(.offLimits))
    }

    @Test func listIsNewestFirstWithoutHiddenItems() throws {
        let rig = try FileRig()
        let old = rig.file("Downloads/old.pdf", "12345")
        rig.file("Downloads/new.pdf")
        rig.file("Downloads/.DS_Store")
        try FileManager.default.setAttributes(
            [.modificationDate: Date(timeIntervalSince1970: 1)], ofItemAtPath: old)
        let got = try rig.tools.run(args(.list, ["~/Downloads"]), held: { nil }).get()
        #expect(got.items?.map(\.name).contains(".DS_Store") == false)
        #expect(got.items?.first(where: { $0.name == "old.pdf" })?.bytes == 5)
        #expect(got.items?.allSatisfy { $0.kind == .file } == true && got.more == 0)
        #expect(rig.tools.run(args(.list, ["~/Library"]), held: { nil }) == .failure(.offLimits))
    }

    @Test func trashMovesEveryItemToTheTrashAndRecordsTheUndo() throws {
        let rig = try FileRig()
        let a = rig.file("Downloads/a.zip")
        let b = rig.file("Downloads/b.zip")
        let two = FileJudged(count: 2, overwrite: false, runnable: false)
        let got = try rig.tools.run(
            args(.trash, ["~/Downloads/a.zip", "~/Downloads/b.zip"], judged: two),
            held: { nil }
        ).get()
        #expect(!rig.exists(a) && !rig.exists(b) && rig.exists(rig.trashDir + "/a.zip"))
        #expect(
            got.undo == [
                FileMove(src: a, dst: rig.trashDir + "/a.zip"),
                FileMove(src: b, dst: rig.trashDir + "/b.zip"),
            ])
    }

    @Test func aTrashWhoseCountChangedOrThatIsStoppedDoesNothing() throws {
        let rig = try FileRig()
        let a = rig.file("Downloads/a.zip")
        let two = FileJudged(count: 2, overwrite: false, runnable: false)
        #expect(
            rig.tools.run(args(.trash, ["~/Downloads/a.zip"], judged: two), held: { nil }) == .failure(.stale)
        )
        #expect(rig.tools.run(args(.trash, ["~/Downloads/a.zip"]), held: { .stopped }) == .failure(.stopped))
        #expect(rig.exists(a))
    }

    @Test func moveAndRenameAskOnlyForAnOverwriteAndTrashTheOldItemFirst() throws {
        let rig = try FileRig()
        let src = rig.file("Downloads/report.pdf", "new")
        let old = rig.file("Documents/report.pdf", "old")
        #expect(
            rig.tools.run(args(.move, ["~/Downloads/report.pdf"], dest: "~/Documents"), held: { nil })
                == .failure(.stale))  // the gate judged no overwrite: refused, nothing moved
        #expect(rig.exists(src))
        let yes = FileJudged(count: 1, overwrite: true, runnable: false)
        let got = try rig.tools.run(
            args(.move, ["~/Downloads/report.pdf"], dest: "~/Documents", judged: yes),
            held: { nil }
        ).get()
        #expect(!rig.exists(src) && (try? String(contentsOfFile: old, encoding: .utf8)) == "new")
        #expect(
            got.undo == [FileMove(src: old, dst: rig.trashDir + "/report.pdf"), FileMove(src: src, dst: old)])
        let renamed = try rig.tools.run(
            args(.rename, ["~/Documents/report.pdf"], name: "Report.pdf"),
            held: { nil }
        ).get()  // case only: the same item, not an overwrite
        #expect(renamed.undo?.last?.dst == rig.home + "/Documents/Report.pdf")
        #expect(
            rig.tools.run(args(.rename, ["~/Documents/Report.pdf"], name: ".env"), held: { nil })
                == .failure(.unsupported))
        #expect(
            rig.tools.run(args(.move, ["~/Documents/Report.pdf"], dest: "~/Library"), held: { nil })
                == .failure(.offLimits))
    }

    @Test func newFolderZipRevealAndOpen() throws {
        let rig = try FileRig()
        let made = try rig.tools.run(args(.newFolder, ["~/Documents/Taxes"]), held: { nil }).get()
        #expect(
            rig.exists(rig.home + "/Documents/Taxes")
                && made.undo == [FileMove(src: nil, dst: rig.home + "/Documents/Taxes")])
        #expect(rig.tools.run(args(.newFolder, ["~/Documents/Taxes"]), held: { nil }) == .failure(.exists))
        #expect(rig.tools.run(args(.newFolder, ["~/Nope/Taxes"]), held: { nil }) == .failure(.notFound))
        FileManager.default.createFile(atPath: rig.home + "/Documents/Taxes.zip", contents: Data())
        let zipped = try rig.tools.run(args(.zip, ["~/Documents/Taxes"]), held: { nil }).get()
        #expect(zipped.undo == [FileMove(src: nil, dst: rig.home + "/Documents/Taxes 2.zip")])
        #expect(rig.zipped.first?.0 == rig.home + "/Documents/Taxes")
        _ = try rig.tools.run(args(.reveal, ["~/Documents/Taxes"]), held: { nil }).get()
        #expect(rig.revealed == [URL(fileURLWithPath: rig.home + "/Documents/Taxes")])
        rig.file("Downloads/setup.pkg")
        #expect(rig.tools.run(args(.open, ["~/Downloads/setup.pkg"]), held: { nil }) == .failure(.stale))
        let run = FileJudged(count: 1, overwrite: false, runnable: true)
        _ = try rig.tools.run(args(.open, ["~/Downloads/setup.pkg"], judged: run), held: { nil }).get()
        #expect(rig.opened.count == 1)
    }

    @Test func aScreenshotIsANewPNGInTheFolder() async throws {
        let rig = try FileRig()
        let shot = FileArgs(op: .screenshot, paths: ["~/Documents"], window: .screen, judged: judged1)
        let got = try await rig.tools.screenshot(shot, held: { nil }, capture: { _ in Self.image() }).get()
        let path = try #require(got.undo?.first?.dst)
        #expect(
            path.hasPrefix(rig.home + "/Documents/Screenshot ") && path.hasSuffix(".png") && rig.exists(path))
        let none = await rig.tools.screenshot(shot, held: { nil }, capture: { _ in nil })
        #expect(none == .failure(.failed))
        let off = FileArgs(op: .screenshot, paths: ["~/Library"], window: .front, judged: judged1)
        #expect(
            await rig.tools.screenshot(off, held: { nil }, capture: { _ in Self.image() })
                == .failure(.offLimits))
    }

    static func image() -> CGImage? {
        let ctx = CGContext(
            data: nil, width: 4, height: 4, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        return ctx?.makeImage()
    }
}
