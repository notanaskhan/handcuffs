import Darwin
import Foundation
import Testing

@testable import HCClient

/// F033 Rev 2 item 4 and Rev 3 item 6: one counts-only JSON line per replay, 0600, capped at 1 MiB.
@Suite(.serialized) struct EventLogTests {
    @Test func oneCountsOnlyLineWithExactKeys() throws {
        let home = TempDir()
        let directory = ClientEventLog.defaultDirectory(environment: ["HOME": home.path])
        #expect(directory == home.path + "/Library/Logs/handcuffs")
        var report = ReplayReport()
        report.released = 2
        report.skipped = 1
        report.replayed = 1
        ClientEventLog(directory: directory).record(report)
        let path = directory + "/" + ClientEventLog.fileName
        let text = try String(contentsOfFile: path, encoding: .utf8)
        let lines = text.split(separator: "\n")
        #expect(lines.count == 1)
        let object = try #require(
            try JSONSerialization.jsonObject(with: Data(lines[0].utf8)) as? [String: Any])
        #expect(Set(object.keys) == ["v", "ts_ns", "event", "released", "skipped", "failed", "rejected"])
        #expect(object["event"] as? String == "release_replay")
        #expect(object["released"] as? Int == 2)
        #expect(object["rejected"] as? Bool == false)
        var info = stat()
        #expect(stat(path, &info) == 0 && info.st_mode & 0o7777 == 0o600)
        #expect(stat(directory, &info) == 0 && info.st_mode & 0o7777 == 0o700)
    }

    @Test func theKillSwitchRecordIsNamedApart() {
        var report = ReplayReport()
        report.leftByFlag = 1
        #expect(ClientEventLog.line(report, tsNs: 5).contains("\"event\":\"release_replay_off\""))
    }

    @Test func aFullLogIsRotatedOnce() throws {
        let dir = TempDir()
        let path = dir.file(ClientEventLog.fileName)
        FileManager.default.createFile(
            atPath: path, contents: Data(repeating: 0x41, count: Int(ClientEventLog.maxBytes) + 1),
            attributes: [.posixPermissions: 0o600])
        ClientEventLog(directory: dir.path).record(ReplayReport())
        #expect(dir.exists(ClientEventLog.rotatedName))
        let fresh = try String(contentsOfFile: path, encoding: .utf8)
        #expect(fresh.split(separator: "\n").count == 1)
    }

    @Test func aSymlinkedLogIsNotFollowed() {
        let dir = TempDir()
        let target = TempDir()
        symlink(target.file("victim"), dir.file(ClientEventLog.fileName))
        ClientEventLog(directory: dir.path).record(ReplayReport())
        #expect(!target.exists("victim"))
    }
}
