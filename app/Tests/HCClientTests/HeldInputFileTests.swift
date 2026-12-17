import Darwin
import Foundation
import HCInput
import HCInputTestSupport
import Testing

@testable import HCClient

/// F033 "The file" tests, contract Rev 3 item 7: the held-input file is written 0600 atomically and read
/// back only when it is exactly what we wrote. Temp dirs only.
@Suite(.serialized) struct HeldInputFileTests {
    static let writer = HeldInputContents.Writer(pid: 31337, startMs: 42)
    static let name = "held-input-31337-42.json"
    static let app = AppIdentity(bundle: "com.example.Sample", launchMs: 7)

    static func contents(_ entries: [HeldEntry]) -> HeldInputContents {
        HeldInputContents(
            mode: "live", writer: writer, records: entries.map { .init(entry: $0, identity: app) })
    }

    static let sample: [HeldEntry] = [
        HeldEntry(input: .modifier(.command), pid: 4242, agent: testAgent),
        HeldEntry(input: .key(0), pid: 4242, agent: testAgent),
        HeldEntry(
            input: .button(.other(4)), pid: 4243, agent: testAgent, location: InputPoint(x: 1.5, y: -2)),
    ]

    @Test func writtenAtomically0600AndReadBackExactly() throws {
        let dir = TempDir()
        let store = HeldInputStore(directory: dir.path)
        try store.write(Self.name, Self.contents(Self.sample))
        #expect(dir.names == [Self.name])  // no temp file left behind
        var info = stat()
        #expect(stat(dir.file(Self.name), &info) == 0)
        #expect(info.st_mode & 0o7777 == 0o600)
        #expect(store.read(Self.name) == .file(Self.contents(Self.sample)))
        try store.write(Self.name, Self.contents([]))
        #expect(dir.names.isEmpty)
        #expect(store.read(Self.name) == .missing)
    }

    @Test func aStaleTempFileIsReplaced() throws {
        let dir = TempDir()
        FileManager.default.createFile(atPath: dir.file(Self.name + ".tmp"), contents: Data("junk".utf8))
        try HeldInputStore(directory: dir.path).write(Self.name, Self.contents(Self.sample))
        #expect(dir.names == [Self.name])
    }

    @Test func aSymlinkedTempIsNotFollowed() throws {
        let dir = TempDir()
        let target = TempDir()
        symlink(target.file("victim"), dir.file(Self.name + ".tmp"))
        try HeldInputStore(directory: dir.path).write(Self.name, Self.contents(Self.sample))
        #expect(!target.exists("victim"))
    }

    enum Bad: CaseIterable {
        case symlinkedFile, hardLinked, mode0644, tooBig, unknownKey, badAgent, tooMany, duplicate
        case modifierKeycode, buttonWithoutPoint, boolAsNumber, floatPid
    }

    @Test(arguments: Bad.allCases)
    func anythingButExactlyWhatWeWroteIsRefused(_ bad: Bad) throws {
        let dir = TempDir()
        let store = HeldInputStore(directory: dir.path)
        try store.write(Self.name, Self.contents(Self.sample))
        let path = dir.file(Self.name)
        let text = try String(contentsOfFile: path, encoding: .utf8)
        switch bad {
        case .symlinkedFile:
            let other = dir.file("real.json")
            try FileManager.default.moveItem(atPath: path, toPath: other)
            symlink(other, path)
        case .hardLinked: link(path, dir.file("extra.json"))
        case .mode0644: chmod(path, 0o644)
        case .tooBig: try ReplayTests.overwrite(path, text + String(repeating: " ", count: 17 * 1024))
        case .unknownKey:
            try ReplayTests.overwrite(path, text.replacingOccurrences(of: "\"v\":1", with: "\"v\":1,\"x\":2"))
        case .badAgent:
            try ReplayTests.overwrite(path, text.replacingOccurrences(of: "agt_cli", with: "agent cli"))
        case .tooMany:
            let entries = (0..<65).map {
                HeldEntry(input: .key(UInt16($0 % 50)), pid: 100 + Int32($0), agent: testAgent)
            }
            let data = try HeldInputCodec.encode(Self.contents(Array(entries.prefix(64))))
            var object = try #require(try JSONSerialization.jsonObject(with: data) as? [String: Any])
            var list = try #require(object["entries"] as? [Any])
            list.append(list[0])
            object["entries"] = list
            try ReplayTests.overwrite(
                path, String(decoding: try JSONSerialization.data(withJSONObject: object), as: UTF8.self))
        case .duplicate:
            let data = try HeldInputCodec.encode(Self.contents([Self.sample[0], Self.sample[0]]))
            try ReplayTests.overwrite(path, String(decoding: data, as: UTF8.self))
        case .modifierKeycode:
            try ReplayTests.overwrite(path, text.replacingOccurrences(of: "\"code\":0", with: "\"code\":56"))
        case .buttonWithoutPoint:
            try ReplayTests.overwrite(path, text.replacingOccurrences(of: "\"x\":1.5,", with: ""))
        case .boolAsNumber:
            try ReplayTests.overwrite(
                path, text.replacingOccurrences(of: "\"code\":0", with: "\"code\":false"))
        case .floatPid:
            try ReplayTests.overwrite(
                path, text.replacingOccurrences(of: "\"pid\":4242", with: "\"pid\":4242.5"))
        }
        #expect(store.read(Self.name) == .invalid)
    }

    @Test func anUnsafeDirectoryRefusesWritesAndListsNothing() throws {
        let dir = TempDir()
        chmod(dir.path, 0o755)
        let store = HeldInputStore(directory: dir.path)
        #expect(throws: HeldInputStore.StoreError.unsafeDirectory) {
            try store.write(Self.name, Self.contents(Self.sample))
        }
        chmod(dir.path, 0o700)
        try store.write(Self.name, Self.contents(Self.sample))
        chmod(dir.path, 0o755)
        #expect(store.names().isEmpty)
        chmod(dir.path, 0o700)
        let link = TempDir()
        let linked = link.file("run")
        symlink(dir.path, linked)
        #expect(HeldInputStore(directory: linked).names().isEmpty)
    }

    @Test func namesMatchExactly() {
        #expect(HeldInputStore.name(writer: .init(pid: 31337, startMs: 42)) == "held-input-31337-42.json")
        #expect(HeldInputStore.isName("held-input-1-0.json"))
        #expect(HeldInputStore.isName("held-input-2147483647-1734000000123.json"))
        for bad in [
            "held-input-1.json", "held-input-.json", "held-input-1-.json", "held-input--1-2.json",
            "held-input-12345678901-1.json", "held-input-1-12345678901234567.json", "held-input-1-2.jsonx",
            "held-input-١-2.json", "held-input-1-2.json.tmp", "held-input-1-2-3.json",
        ] {
            #expect(!HeldInputStore.isName(bad), "\(bad)")
        }
    }
}
