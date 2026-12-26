import Foundation
import HCProtocol
import Testing

@testable import HCClient

/// fix-actions (protocol v1.32): `put_back`, an undo's way out of the user's own Trash, on a temp folder.
struct FilesPutBackTests {
    func putBack(_ path: String, to dest: String) -> FileArgs {
        FileArgs(op: .putBack, paths: [path], dest: dest, name: nil, window: nil, judged: judged1)
    }

    func trashed(_ rig: FileRig, _ name: String) throws -> String {
        let trash = rig.home + "/.Trash"
        try FileManager.default.createDirectory(atPath: trash, withIntermediateDirectories: true)
        let path = trash + "/" + name
        FileManager.default.createFile(atPath: path, contents: Data("x".utf8))
        return path
    }

    @Test func anItemInTheTrashGoesBackWhereItWas() throws {
        let rig = try FileRig()
        let item = try trashed(rig, "old-scratch.txt")
        let dest = rig.home + "/Documents/old-scratch.txt"
        let got = try rig.tools.run(putBack(item, to: dest), held: { nil }).get()
        #expect(rig.exists(dest) && !rig.exists(item))
        #expect(got.undo == [FileMove(src: item, dst: dest)])
    }

    @Test func neverOverAnExistingItem() throws {
        let rig = try FileRig()
        let item = try trashed(rig, "a.txt")
        let dest = rig.file("Documents/a.txt", "mine")
        #expect(rig.tools.run(putBack(item, to: dest), held: { nil }).failureValue == .exists)
        let kept = try String(contentsOfFile: dest, encoding: .utf8)
        #expect(rig.exists(item) && kept == "mine")
    }

    @Test func onlyFromTheUsersOwnTrashAndOnlyIntoHome() throws {
        let rig = try FileRig()
        let item = try trashed(rig, "b.txt")
        let notTrash = rig.file("Documents/c.txt")
        #expect(
            rig.tools.run(putBack(notTrash, to: rig.home + "/d.txt"), held: { nil }).failureValue
                == .offLimits)
        let elsewhere = rig.outside + "/e.txt"
        FileManager.default.createFile(atPath: elsewhere, contents: Data())
        #expect(
            rig.tools.run(putBack(elsewhere, to: rig.home + "/e.txt"), held: { nil }).failureValue
                == .offLimits)
        #expect(
            rig.tools.run(putBack(item, to: rig.outside + "/b.txt"), held: { nil }).failureValue == .offLimits
        )
        #expect(
            rig.tools.run(putBack(item, to: rig.home + "/.ssh/b.txt"), held: { nil }).failureValue
                == .offLimits)
        let missing = rig.home + "/.Trash/gone.txt"
        #expect(
            rig.tools.run(putBack(missing, to: rig.home + "/g.txt"), held: { nil }).failureValue == .notFound)
        #expect(rig.exists(item))
    }

    @Test func aStopBeforeTheMoveMovesNothing() throws {
        let rig = try FileRig()
        let item = try trashed(rig, "f.txt")
        let dest = rig.home + "/Documents/f.txt"
        #expect(rig.tools.run(putBack(item, to: dest), held: { .stopped }).failureValue == .stopped)
        #expect(rig.exists(item) && !rig.exists(dest))
    }
}
