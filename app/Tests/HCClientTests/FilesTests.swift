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
    var defaultApps: [String: String] = [:]

    init() throws {
        let base = FileManager.default.temporaryDirectory.appendingPathComponent(
            "hc-files-\(UUID().uuidString)")
        try FileManager.default.createDirectory(atPath: base.path, withIntermediateDirectories: true)
        let real = FileConfine.realpath(base.path)!
        home = real + "/home"
        outside = real + "/outside"
        trashDir = real + "/trash"
        for dir in [
            home + "/Desktop",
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
                zip: { [self] source, archive, held in
                    zipped.append((source, archive))
                    if held() != nil { return false }
                    return FileManager.default.createFile(atPath: archive, contents: Data())
                },
                trash: { url in
                    let dest = trash + "/" + url.lastPathComponent
                    return (try? FileManager.default.moveItem(atPath: url.path, toPath: dest)) != nil
                        ? dest : nil
                },
                defaultApp: { [self] url in defaultApps[url.pathExtension] },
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

    /// The brain's two steps: the stat for `op`, then `op` with the stat's facts as `judged`.
    func judged(_ rig: FileRig, _ op: FileOp, _ paths: [String], dest: String? = nil, name: String? = nil)
        throws
        -> FileArgs
    {
        let stat = FileArgs(op: .stat, paths: paths, dest: dest, name: name, purpose: op)
        let facts = try #require(try rig.tools.run(stat, held: { nil }).get().facts)
        return FileArgs(
            op: op, paths: paths, dest: dest, name: name,
            judged: FileJudged(
                count: facts.count, overwrite: facts.overwrite, runnable: facts.runnable, items: facts.items))
    }

    @Test func statNamesEachResolvedItemAndCountsWhatIsInsideFolders() throws {
        let rig = try FileRig()
        rig.file("Downloads/a.dmg")
        try FileManager.default.createDirectory(
            atPath: rig.home + "/Downloads/Old/x", withIntermediateDirectories: true)
        rig.file("Downloads/Old/x/1.txt")
        rig.file("Downloads/Old/.hidden")
        let stat = FileArgs(op: .stat, paths: ["~/Downloads/a.dmg", "~/Downloads/Old"], purpose: .trash)
        let facts = try #require(try rig.tools.run(stat, held: { nil }).get().facts)
        #expect(facts.count == 2 && facts.folder == "Downloads" && !facts.runnable)
        #expect(facts.items.map(\.name) == ["a.dmg", "Old"] && facts.items.map(\.kind) == [.file, .folder])
        #expect(facts.items[1].inside == 3 && facts.items[0].id.contains(":"))
        let open = FileArgs(op: .stat, paths: ["~/Downloads/a.dmg"], purpose: .open)
        #expect((try? rig.tools.run(open, held: { nil }).get())?.facts?.runnable == true)
        let noPurpose = FileArgs(op: .stat, paths: ["~/Downloads/a.dmg"])
        #expect(rig.tools.run(noPurpose, held: { nil }) == .failure(.unsupported))
        let missing = FileArgs(op: .stat, paths: ["~/Downloads/missing"], purpose: .trash)
        #expect(rig.tools.run(missing, held: { nil }) == .failure(.notFound))
    }

    @Test func aFolderWithAnUnreadableSubfolderHasNoCount() throws {
        // ADR 0081 security pass: an unknown count makes the brain ask before a trash
        let rig = try FileRig()
        let locked = rig.home + "/Downloads/Old/locked"
        try FileManager.default.createDirectory(atPath: locked, withIntermediateDirectories: true)
        rig.file("Downloads/Old/locked/secret.txt")
        try FileManager.default.setAttributes([.posixPermissions: 0o000], ofItemAtPath: locked)
        defer { try? FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: locked) }
        #expect(FileItems.count(inside: rig.home + "/Downloads/Old") == nil)
        #expect(FileItems.count(inside: rig.home + "/Downloads/missing") == nil)
    }

    @Test func homeAndTopLevelHomeFoldersAreNeverTrashedMovedOrRenamed() throws {
        let rig = try FileRig()
        for op: FileOp in [.trash, .move, .rename] {
            for raw in ["~", "~/Documents", "~/Downloads/", rig.home + "/Desktop"] {
                try FileManager.default.createDirectory(
                    atPath: rig.home + "/Desktop", withIntermediateDirectories: true)
                let stat = FileArgs(op: .stat, paths: [raw], dest: "~/Downloads", name: "x", purpose: op)
                #expect(rig.tools.run(stat, held: { nil }) == .failure(.offLimits), "\(op) \(raw)")
            }
        }
        rig.file("loose.txt")  // a file right in home is fine
        _ = try judged(rig, .trash, ["~/loose.txt"])
    }

    @Test func aSymbolicLinkIsTrashedAsTheLinkNeverItsTarget() throws {
        let rig = try FileRig()
        let target = rig.file("Documents/keep.txt")
        let link = rig.home + "/Downloads/keep-link"
        try FileManager.default.createSymbolicLink(atPath: link, withDestinationPath: target)
        try FileManager.default.createSymbolicLink(
            atPath: rig.home + "/Downloads/out", withDestinationPath: rig.outside)
        let trash = try judged(rig, .trash, ["~/Downloads/keep-link", "~/Downloads/out"])
        #expect(trash.judged?.items.map(\.kind) == [.link, .link])
        let got = try rig.tools.run(trash, held: { nil }).get()
        #expect(rig.exists(target) && rig.exists(rig.outside) && !FileItems.exists(link))
        #expect(got.undo?.first?.src == link)
    }

    @Test func anItemThatChangedSinceTheStatIsStale() throws {
        let rig = try FileRig()
        try FileManager.default.createDirectory(
            atPath: rig.home + "/Downloads/Old", withIntermediateDirectories: true)
        let a = rig.file("Downloads/a.zip")
        let grew = try judged(rig, .trash, ["~/Downloads/Old"])
        rig.file("Downloads/Old/new.txt")  // the folder now holds more than the card said
        #expect(rig.tools.run(grew, held: { nil }) == .failure(.stale))
        let swapped = try judged(rig, .trash, ["~/Downloads/a.zip"])
        try FileManager.default.removeItem(atPath: a)
        rig.file("Downloads/a.zip")  // same name, another file (inode)
        #expect(rig.tools.run(swapped, held: { nil }) == .failure(.stale))
        #expect(rig.tools.run(args(.trash, ["~/Downloads/a.zip"]), held: { nil }) == .failure(.stale))
        let fresh = try judged(rig, .trash, ["~/Downloads/a.zip"])
        #expect(rig.tools.run(fresh, held: { .stopped }) == .failure(.stopped) && rig.exists(a))
    }

    @Test func trashMovesEveryItemToTheTrashAndRecordsTheUndo() throws {
        let rig = try FileRig()
        let a = rig.file("Downloads/a.zip")
        let b = rig.file("Downloads/b.zip")
        let got = try rig.tools.run(
            try judged(rig, .trash, ["~/Downloads/a.zip", "~/Downloads/b.zip"]), held: { nil }
        )
        .get()
        #expect(!rig.exists(a) && !rig.exists(b) && rig.exists(rig.trashDir + "/a.zip"))
        #expect(
            got.undo == [
                FileMove(src: a, dst: rig.trashDir + "/a.zip"),
                FileMove(src: b, dst: rig.trashDir + "/b.zip"),
            ])
    }

    @Test func moveAndRenameAskOnlyForAnOverwriteAndTrashTheOldItemFirst() throws {
        let rig = try FileRig()
        let src = rig.file("Downloads/report.pdf", "new")
        let old = rig.file("Documents/report.pdf", "old")
        var plain = try judged(rig, .move, ["~/Downloads/report.pdf"], dest: "~/Documents")
        #expect(plain.judged?.overwrite == true)
        plain.judged?.overwrite = false  // the gate judged no overwrite: refused, nothing moved
        #expect(rig.tools.run(plain, held: { nil }) == .failure(.stale) && rig.exists(src))
        let yes = try judged(rig, .move, ["~/Downloads/report.pdf"], dest: "~/Documents")
        let got = try rig.tools.run(yes, held: { nil }).get()
        #expect(!rig.exists(src) && (try? String(contentsOfFile: old, encoding: .utf8)) == "new")
        #expect(
            got.undo == [FileMove(src: old, dst: rig.trashDir + "/report.pdf"), FileMove(src: src, dst: old)])
        let rename = try judged(rig, .rename, ["~/Documents/report.pdf"], name: "Report.pdf")
        #expect(rename.judged?.overwrite == false)  // case only: the same item, not an overwrite
        #expect(
            try rig.tools.run(rename, held: { nil }).get().undo?.last?.dst == rig.home
                + "/Documents/Report.pdf")
        let hidden = FileArgs(op: .stat, paths: ["~/Documents/Report.pdf"], name: ".env", purpose: .rename)
        #expect(rig.tools.run(hidden, held: { nil }) == .failure(.unsupported))
        let library = FileArgs(
            op: .stat, paths: ["~/Documents/Report.pdf"], dest: "~/Library", purpose: .move)
        #expect(rig.tools.run(library, held: { nil }) == .failure(.offLimits))
    }

    @Test func runnableIsTypeBasedWithTheExtensionListAndTheDefaultAppAsBackstops() throws {
        let rig = try FileRig()
        for name in ["go.command", "site.webloc", "cert.p12", "a.sh", "disk.img", "x.shortcut", "notes.txt"] {
            rig.file("Downloads/" + name)
        }
        let tool = rig.file("Downloads/tool")
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: tool)
        rig.file("Downloads/odd.foo")
        rig.defaultApps["foo"] = "com.apple.Terminal"
        let t = rig.tools
        for name in [
            "go.command", "site.webloc", "cert.p12", "a.sh", "disk.img", "x.shortcut", "tool", "odd.foo",
        ] {
            #expect(t.runnable(rig.home + "/Downloads/" + name), "\(name)")
        }
        #expect(!t.runnable(rig.home + "/Downloads/notes.txt"))
    }

    @Test func anAliasOpensItsTargetOnlyInsideHomeAndTheCardNamesTheTarget() throws {
        let rig = try FileRig()
        let pkg = rig.file("Documents/Setup.pkg")
        let outside = rig.outside + "/evil.command"
        FileManager.default.createFile(atPath: outside, contents: Data())
        for (name, target) in [("in.alias", pkg), ("out.alias", outside)] {
            let data = try URL(fileURLWithPath: target).bookmarkData(options: .suitableForBookmarkFile)
            try URL.writeBookmarkData(data, to: URL(fileURLWithPath: rig.home + "/Desktop/" + name))
        }
        #expect(FileItems.isAlias(rig.home + "/Desktop/in.alias"))
        let stat = FileArgs(op: .stat, paths: ["~/Desktop/out.alias"], purpose: .open)
        #expect(rig.tools.run(stat, held: { nil }) == .failure(.offLimits))
        let open = try judged(rig, .open, ["~/Desktop/in.alias"])
        #expect(open.judged?.items.first?.name == "Setup.pkg" && open.judged?.runnable == true)
        _ = try rig.tools.run(open, held: { nil }).get()
        #expect(rig.opened == [URL(fileURLWithPath: pkg)])
    }

    @Test func newFolderZipAndReveal() throws {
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
        #expect(rig.tools.run(args(.zip, ["~/Documents/Taxes"]), held: { .stopped }) == .failure(.stopped))
        _ = try rig.tools.run(args(.reveal, ["~/Documents/Taxes"]), held: { nil }).get()
        #expect(rig.revealed == [URL(fileURLWithPath: rig.home + "/Documents/Taxes")])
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
        #expect(rig.tools.run(args(.list, ["~/Library"]), held: { nil }) == .failure(.offLimits))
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

/// Security pass M4: the zip process is watched; a stop terminates it, before or after the step returned.
struct ZipWatchTests {
    @Test func aFinishedZipIsFinished() {
        let polls = Box(0)
        let got = ZipWatch.watch(
            running: {
                polls.update { $0 += 1 }
                return polls.get < 3
            }, held: { nil }, waitMs: 1000, stop: {}, sleepMs: { _ in })
        #expect(got == .finished)
    }

    @Test func aStopTerminatesTheZipWhileTheStepWaits() {
        let stopped = Box(false)
        let got = ZipWatch.watch(
            running: { !stopped.get }, held: { .stopped }, waitMs: 1000,
            stop: { stopped.update { $0 = true } },
            sleepMs: { _ in })
        #expect(got == .stopped && stopped.get)
    }

    @Test func aLongZipKeepsBeingWatchedAndALaterStopEndsIt() {
        let stopped = Box(false)
        let held = Box<InputReason?>(nil)
        let later = Box<(@Sendable () -> Void)?>(nil)
        let got = ZipWatch.watch(
            running: { !stopped.get }, held: { held.get }, waitMs: 300,
            stop: { stopped.update { $0 = true } },
            sleepMs: { _ in }, background: { job in later.update { $0 = job } })
        #expect(got == .stillRunning && !stopped.get)
        held.update { $0 = .stopped }
        later.get?()
        #expect(stopped.get)
    }
}
