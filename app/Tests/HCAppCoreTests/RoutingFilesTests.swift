import Darwin
import Foundation
import Testing

@testable import HCAppCore

/// F154 § 0.4 (D2) and § 0.9: the strict `[planner] provider` scanner over the shared corpus, the fd-checked
/// reader, and the writer. Real files go to a per-test temp base, never the user's Application Support.
@Suite struct RoutingFilesTests {
    // --- RoutingScan (D2 b, d; Rev 2.1 notes 3 and 4) -------------------------------------------------------

    @Test func theScannerReturnsExactlyTheManifestForEveryCorpusFile() throws {
        let manifest = try SetupGoldens.scanManifest()
        #expect(manifest.count >= 70)
        for (name, expected) in manifest {
            #expect(RoutingScan.plannerProvider(try SetupGoldens.scanFile(name)) == expected, "\(name)")
        }
    }

    @Test func theScannerReportsACustomHost() throws {  // security L3, mutant 46
        for entry in try SetupGoldens.manifest() {
            let scanned = RoutingScan.planner(try SetupGoldens.golden(entry.name))
            #expect(scanned?.customHost == entry.customHost, "\(entry.name)")
        }
        #expect(RoutingScan.planner(try SetupGoldens.scanFile("custom-host-flag.toml"))?.customHost == true)
        #expect(RoutingScan.planner(try SetupGoldens.scanFile("custom-host-in-stt.toml"))?.customHost == true)
        #expect(
            RoutingScan.planner(try SetupGoldens.scanFile("handwritten-batch-b.toml"))?.customHost == false)
        let off = "[planner]\nprovider = \"anthropic\"\nallow_custom_host = false\n"
        #expect(RoutingScan.planner(Array(off.utf8))?.customHost == false)
    }

    @Test func keyEnvInThePlannerFailsClosed() {  // note 4, mutant 44
        let plain = "[planner]\nprovider = \"anthropic\"\nmodel = \"x\"\n"
        #expect(RoutingScan.plannerProvider(Array(plain.utf8)) == "anthropic")
        let named = plain + "key_env = \"HC_ANTHROPIC_KEY\"\n"
        #expect(RoutingScan.plannerProvider(Array(named.utf8)) == nil)
        // Another table's key_env is not the planner's.
        let other = "[decisions]\nkey_env = \"HC_OPENAI_KEY\"\n" + plain
        #expect(RoutingScan.plannerProvider(Array(other.utf8)) == "anthropic")
    }

    // --- RoutingPeek (D2 a) ----------------------------------------------------------------------------------

    @Test func peekReadsAPrivateFileAndCreatesNothing() throws {
        let temp = try TempBase()
        let location = temp.location
        #expect(RoutingPeek.peek(location, files: RealSetupFiles()) == .missing)
        #expect(!FileManager.default.fileExists(atPath: temp.folder))  // never created by a read
        try temp.makeFolder()
        #expect(RoutingPeek.peek(location, files: RealSetupFiles()) == .missing)
        try temp.writeFile("[planner]\nprovider = \"openai\"\n")
        #expect(RoutingPeek.peek(location, files: RealSetupFiles()) == .bytes(Array(temp.fileText.utf8)))
    }

    @Test func peekRefusesUnsafeFilesAndFolders() throws {
        let temp = try TempBase()
        try temp.makeFolder()
        try temp.writeFile("x")
        chmod(temp.file, 0o620)
        #expect(RoutingPeek.peek(temp.location, files: RealSetupFiles()) == .refused(.notOwned))
        chmod(temp.file, 0o600)
        chmod(temp.folder, 0o770)
        #expect(RoutingPeek.peek(temp.location, files: RealSetupFiles()) == .refused(.notOwned))
        chmod(temp.folder, 0o700)
        #expect(RoutingPeek.peek(temp.location, files: FakeSetupFiles(uid: 0)) == .refused(.notOwned))
        #expect(RoutingPeek.peek(temp.location, files: FakeSetupFiles(acl: .yes)) == .refused(.notOwned))
        #expect(RoutingPeek.peek(temp.location, files: FakeSetupFiles(acl: .cantTell)) == .refused(.notOwned))
        unlink(temp.file)
        symlink("/etc/hosts", temp.file)
        #expect(RoutingPeek.peek(temp.location, files: RealSetupFiles()) == .refused(.notPlainFile))
        unlink(temp.file)
        mkfifo(temp.file, 0o600)
        #expect(RoutingPeek.peek(temp.location, files: RealSetupFiles()) == .refused(.notPlainFile))
        unlink(temp.file)
        try temp.writeFile(String(repeating: "#", count: 64 * 1024 + 1))
        #expect(RoutingPeek.peek(temp.location, files: RealSetupFiles()) == .refused(.tooLarge))
    }

    @Test func peekRefusesASymlinkedFolder() throws {
        let temp = try TempBase()
        let elsewhere = temp.base + "/elsewhere"
        mkdir(elsewhere, 0o700)
        symlink(elsewhere, temp.folder)
        #expect(RoutingPeek.peek(temp.location, files: RealSetupFiles()) == .refused(.notOwned))
    }

    // --- RoutingWriter (§ 0.9) -------------------------------------------------------------------------------

    static let bytes = Array("[planner]\nprovider = \"anthropic\"\nmodel = \"claude-opus-5-5\"\n".utf8)

    @Test func aNewFolderIs0700AndTheFile0600EvenUnderUmaskZero() throws {
        let temp = try TempBase()
        let old = umask(0)
        defer { umask(old) }
        var renamed = 0
        let outcome = RoutingWriter(location: temp.location).write(Self.bytes, lastSaved: nil) {
            renamed += 1
        }
        #expect(outcome == .written && renamed == 1)
        #expect(temp.mode(temp.folder) == 0o700 && temp.mode(temp.file) == 0o600)
        #expect(temp.fileBytes == Self.bytes)
        #expect(temp.names == ["routing.toml"])  // no temp file left
    }

    @Test func aForeignFileNeedsConfirmationThenIsReplaced() throws {  // mutant 41
        let temp = try TempBase()
        try temp.makeFolder()
        try temp.writeFile("# mine\n[planner]\nprovider = \"openai\"\n")
        let writer = RoutingWriter(location: temp.location)
        #expect(writer.write(Self.bytes, lastSaved: nil) {} == .needsConfirm)
        #expect(temp.fileText.hasPrefix("# mine"))
        #expect(writer.write(Self.bytes, lastSaved: Array("other".utf8)) {} == .needsConfirm)
        #expect(writer.write(Self.bytes, lastSaved: nil, confirmed: true) {} == .written)
        #expect(temp.fileBytes == Self.bytes)
        // our own last rendering, unchanged on disk: no confirmation
        let next = Array("[planner]\nprovider = \"openai\"\nmodel = \"gpt-6-luna\"\n".utf8)
        #expect(writer.write(next, lastSaved: Self.bytes) {} == .written)
    }

    @Test func unsafeDestinationsAreRefusedWithTheirReason() throws {
        let temp = try TempBase()
        try temp.makeFolder()
        symlink("/etc/hosts", temp.file)
        let writer = RoutingWriter(location: temp.location)
        #expect(writer.write(Self.bytes, lastSaved: nil, confirmed: true) {} == .refused(.notPlainFile))
        unlink(temp.file)
        mkdir(temp.file, 0o700)
        #expect(writer.write(Self.bytes, lastSaved: nil, confirmed: true) {} == .refused(.notPlainFile))
        rmdir(temp.file)
        try temp.writeFile("x")
        chmod(temp.file, 0o660)
        #expect(writer.write(Self.bytes, lastSaved: nil, confirmed: true) {} == .refused(.notOwned))
        chmod(temp.file, 0o600)
        let foreign = RoutingWriter(location: temp.location, files: FakeSetupFiles(uid: 0))
        #expect(foreign.write(Self.bytes, lastSaved: nil, confirmed: true) {} == .refused(.folderUnsafe))
        let fileACL = RoutingWriter(location: temp.location, files: FakeSetupFiles(fileACL: .yes))
        #expect(fileACL.write(Self.bytes, lastSaved: nil, confirmed: true) {} == .refused(.notOwned))
        unlink(temp.file)
        try temp.writeFile(String(repeating: "#", count: 64 * 1024 + 1))
        #expect(writer.write(Self.bytes, lastSaved: nil, confirmed: true) {} == .refused(.tooLarge))
        #expect(temp.names == ["routing.toml"])
    }

    @Test func aSymlinkedOrSharedFolderIsRefused() throws {
        let temp = try TempBase()
        let elsewhere = temp.base + "/elsewhere"
        mkdir(elsewhere, 0o700)
        symlink(elsewhere, temp.folder)
        let writer = RoutingWriter(location: temp.location)
        #expect(writer.write(Self.bytes, lastSaved: nil) {} == .refused(.folderUnsafe))
        unlink(temp.folder)
        try temp.makeFolder()
        chmod(temp.folder, 0o777)
        #expect(writer.write(Self.bytes, lastSaved: nil) {} == .refused(.folderUnsafe))
        #expect(!FileManager.default.fileExists(atPath: temp.file))
    }

    @Test func aFailedWriteLeavesTheOldFileAndNoTempFile() throws {
        let temp = try TempBase()
        try temp.makeFolder()
        try temp.writeFile("old")
        let writer = RoutingWriter(location: temp.location)
        writer.writeAll = { _, _ in false }
        var renamed = 0
        #expect(writer.write(Self.bytes, lastSaved: Array("old".utf8)) { renamed += 1 } == .refused(.failed))
        #expect(temp.fileText == "old" && temp.names == ["routing.toml"] && renamed == 0)
    }

    @Test func aFolderSyncFailureIsReportedAfterTheRename() throws {  // item 9
        let temp = try TempBase()
        let writer = RoutingWriter(location: temp.location)
        var events: [String] = []
        writer.syncFolder = { _ in
            events.append("sync")
            return false
        }
        let outcome = writer.write(Self.bytes, lastSaved: nil) { events.append("renamed") }
        #expect(outcome == .writtenUnsynced && events == ["renamed", "sync"])
        #expect(temp.fileBytes == Self.bytes)
    }

    @Test func oneWriterAtATime() throws {  // mutant 10
        let temp = try TempBase()
        try temp.makeFolder()
        let held = open(temp.folder, O_RDONLY | O_DIRECTORY)
        defer { close(held) }
        #expect(flock(held, LOCK_EX | LOCK_NB) == 0)
        let writer = RoutingWriter(location: temp.location)
        #expect(writer.write(Self.bytes, lastSaved: nil) {} == .refused(.busy))
        #expect(!FileManager.default.fileExists(atPath: temp.file))
        flock(held, LOCK_UN)
        #expect(writer.write(Self.bytes, lastSaved: nil) {} == .written)
    }

    @Test func theWriterSourceRunsOffMainAndNeverTruncatesInPlace() throws {  // mutants 6, 7, 11
        let file = try AppSources.files(in: ["HCAppCore"]).first {
            $0.path == "HCAppCore/RoutingWriter.swift"
        }
        let code = try #require(file?.code)
        #expect(code.contains("dispatchPrecondition(condition: .notOnQueue(.main))"))
        #expect(!code.contains("O_TRUNC"))
        #expect(code.contains("fchmod(") && code.contains("O_EXCL") && code.contains("renameat("))
    }
}

/// A temp Application Support stand-in (G-K5: never the user's).
struct TempBase {
    let base: String

    init() throws {
        var template = Array((NSTemporaryDirectory() + "hc-f154-XXXXXX").utf8CString)
        guard let made = mkdtemp(&template) else { throw CocoaError(.fileWriteUnknown) }
        base = String(cString: made)
    }

    var location: RoutingLocation { RoutingLocation(base: base) }
    var folder: String { base + "/handcuffs" }
    var file: String { folder + "/routing.toml" }
    var fileBytes: [UInt8] { Array((try? Data(contentsOf: URL(fileURLWithPath: file))) ?? Data()) }
    var fileText: String { String(decoding: fileBytes, as: UTF8.self) }
    var names: [String] { ((try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? []).sorted() }

    func makeFolder() throws {
        guard mkdir(folder, 0o700) == 0 || errno == EEXIST else { throw CocoaError(.fileWriteUnknown) }
        chmod(folder, 0o700)
    }

    func writeFile(_ text: String) throws {
        try Data(text.utf8).write(to: URL(fileURLWithPath: file))
        chmod(file, 0o600)
    }

    func mode(_ path: String) -> mode_t {
        var info = stat()
        lstat(path, &info)
        return info.st_mode & 0o777
    }
}

/// Real descriptors, with the owner or ACL answer replaced (the brain's FileAccess pattern).
struct FakeSetupFiles: SetupFiles {
    enum ACL: Sendable { case real, yes, no, cantTell }

    var uid: uid_t?
    var acl: ACL = .real
    var fileACL: ACL = .real

    init(uid: uid_t? = nil, acl: ACL = .real, fileACL: ACL = .real) {
        self.uid = uid
        self.acl = acl
        self.fileACL = fileACL
    }

    func facts(_ fd: Int32) -> FileFacts? {
        guard var facts = RealSetupFiles().facts(fd) else { return nil }
        if let uid { facts.uid = uid }
        return facts
    }

    func currentUID() -> uid_t { RealSetupFiles().currentUID() }

    func hasACL(_ fd: Int32) -> Bool? {
        let isDir = (RealSetupFiles().facts(fd)?.mode ?? 0) & S_IFMT == S_IFDIR
        let answer = isDir ? acl : (fileACL == .real ? acl : fileACL)
        switch answer {
        case .real: return RealSetupFiles().hasACL(fd)
        case .yes: return true
        case .no: return false
        case .cantTell: return nil
        }
    }
}
