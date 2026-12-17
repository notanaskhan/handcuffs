import Darwin
import Foundation
import HCInput

/// The held-input files in the run dir (F033, ADR 0011): `held-input-<writer pid>-<writer start ms>.json`,
/// next to `brain.sock`, so a later client that reuses a dead writer's pid never overwrites its file. The only file in the client that reads, writes or removes them.
///
/// - Directory: opened `O_DIRECTORY | O_NOFOLLOW` before every operation, and it must be ours and 0700.
///   Otherwise writes throw (so a Live down is refused) and listing finds nothing.
/// - Write: a stale `<name>.tmp` is unlinked, the temp file is created `O_CREAT | O_EXCL | O_NOFOLLOW`
///   mode 0600, written whole, then renamed over the name. No `fsync`: the file must survive a process
///   crash or SIGKILL, which the page cache does; a kernel panic or power loss restarts the apps too.
/// - Read: `O_NOFOLLOW`, then the descriptor must be a regular file, ours, mode 0600, one link, at most
///   `HeldInputCodec.maxBytes`. Anything else is `.invalid`.
public final class HeldInputStore: Sendable {
    public enum Read: Equatable, Sendable {
        case missing
        case invalid
        case file(HeldInputContents)
    }

    public enum StoreError: Error, Equatable {
        case unsafeDirectory
        case io(errno: Int32)
    }

    public let directory: String

    public init(directory: String) {
        self.directory = directory
    }

    /// The file this writer (pid and process start) writes.
    public static func name(writer: HeldInputContents.Writer) -> String {
        "held-input-\(writer.pid)-\(writer.startMs).json"
    }

    /// The writer a well-formed name claims (pid, start ms); nil for any other name. Only a hint for
    /// skipping a running writer's file unread: a file that is read must still name its own writer.
    public static func writer(fromName name: String) -> HeldInputContents.Writer? {
        guard isName(name) else { return nil }
        let parts = name.dropFirst("held-input-".count).dropLast(".json".count).split(separator: "-")
        guard let pid = Int32(parts[0]), pid > 0, let start = Int64(parts[1]) else { return nil }
        return HeldInputContents.Writer(pid: pid, startMs: start)
    }

    /// True for exactly `held-input-<1 to 10 digits>-<1 to 16 digits>.json`.
    public static func isName(_ name: String) -> Bool {
        guard name.hasPrefix("held-input-"), name.hasSuffix(".json") else { return false }
        let parts = name.dropFirst("held-input-".count).dropLast(".json".count).split(
            separator: "-", omittingEmptySubsequences: false)
        guard parts.count == 2, (1...10).contains(parts[0].count), (1...16).contains(parts[1].count) else {
            return false
        }
        return parts.allSatisfy { $0.allSatisfy { $0.isASCII && $0.isNumber } }
    }

    /// The held-input file names in the directory, sorted; empty when the directory is missing or unsafe.
    public func names() -> [String] {
        guard let dirFD = try? openDirectory() else { return [] }
        defer { close(dirFD) }
        guard let all = try? FileManager.default.contentsOfDirectory(atPath: directory) else { return [] }
        return all.filter(Self.isName).sorted()
    }

    public func read(_ name: String) -> Read {
        guard Self.isName(name), let dirFD = try? openDirectory() else { return .invalid }
        defer { close(dirFD) }
        let fd = openat(dirFD, name, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK)
        if fd < 0 { return errno == ENOENT ? .missing : .invalid }
        defer { close(fd) }
        var info = stat()
        guard fstat(fd, &info) == 0, info.st_mode & S_IFMT == S_IFREG, info.st_uid == getuid(),
            info.st_mode & 0o7777 == 0o600, info.st_nlink == 1, info.st_size <= HeldInputCodec.maxBytes
        else { return .invalid }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        while true {
            let count = Darwin.read(fd, &buffer, buffer.count)
            if count < 0 {
                if errno == EINTR { continue }
                return .invalid
            }
            if count == 0 { break }
            data.append(contentsOf: buffer[0..<count])
            if data.count > HeldInputCodec.maxBytes { return .invalid }
        }
        guard let contents = HeldInputCodec.decode(data) else { return .invalid }
        return .file(contents)
    }

    /// Writes `contents` to `name` atomically; no records → the file is removed.
    public func write(_ name: String, _ contents: HeldInputContents) throws(StoreError) {
        guard Self.isName(name) else { throw .unsafeDirectory }
        if contents.records.isEmpty { return try delete(name) }
        let data: Data
        do {
            data = try HeldInputCodec.encode(contents)
        } catch {
            throw .io(errno: EFBIG)
        }
        let dirFD = try openDirectory()
        defer { close(dirFD) }
        let temp = name + ".tmp"
        unlinkat(dirFD, temp, 0)
        let fd = openat(dirFD, temp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0o600)
        guard fd >= 0 else { throw .io(errno: errno) }
        var failure: Int32 = 0
        if fchmod(fd, 0o600) != 0 { failure = errno }
        if failure == 0 {
            failure = data.withUnsafeBytes { raw -> Int32 in
                var offset = 0
                while offset < raw.count {
                    let written = Darwin.write(fd, raw.baseAddress! + offset, raw.count - offset)
                    if written < 0 {
                        if errno == EINTR { continue }
                        return errno
                    }
                    offset += written
                }
                return 0
            }
        }
        close(fd)
        if failure == 0, renameat(dirFD, temp, dirFD, name) != 0 { failure = errno }
        if failure != 0 {
            unlinkat(dirFD, temp, 0)
            throw .io(errno: failure)
        }
    }

    /// Removes `name` (a missing file is fine).
    public func delete(_ name: String) throws(StoreError) {
        guard Self.isName(name) else { throw .unsafeDirectory }
        let dirFD = try openDirectory()
        defer { close(dirFD) }
        if unlinkat(dirFD, name, 0) != 0, errno != ENOENT { throw .io(errno: errno) }
    }

    /// The directory, opened without following a symlink; ours and 0700, or it throws.
    private func openDirectory() throws(StoreError) -> Int32 {
        let fd = open(directory, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
        guard fd >= 0 else { throw .unsafeDirectory }
        var info = stat()
        guard fstat(fd, &info) == 0, info.st_uid == getuid(), info.st_mode & 0o7777 == 0o700 else {
            close(fd)
            throw .unsafeDirectory
        }
        return fd
    }
}

/// The live session's journal (F033): this client's own `held-input-<pid>.json`. A non-empty snapshot is
/// written only while `isLive()` is true; otherwise it throws, so the down is `.unjournaled` and nothing
/// is posted. The identity of each pid is looked up once and cached.
public final class HeldInputJournal: LedgerJournal, @unchecked Sendable {
    public struct NotLive: Error {}

    private let store: HeldInputStore
    private let writer: HeldInputContents.Writer
    private let isLive: @Sendable () -> Bool
    private let identity: @Sendable (Int32) -> AppIdentity?
    private let lock = NSLock()
    /// F064: keyed by pid **and** process start, so a reused pid gets its new app's identity.
    private var known: [Key: AppIdentity] = [:]

    private struct Key: Hashable {
        var pid: Int32
        var startMs: Int64?
    }

    public init(
        store: HeldInputStore, writer: HeldInputContents.Writer,
        isLive: @escaping @Sendable () -> Bool, identity: @escaping @Sendable (Int32) -> AppIdentity?
    ) {
        self.store = store
        self.writer = writer
        self.isLive = isLive
        self.identity = identity
    }

    public func write(_ entries: [HeldEntry]) throws {
        if !entries.isEmpty, !isLive() { throw NotLive() }
        let records = entries.map { entry in
            HeldInputContents.Record(entry: entry, identity: lookup(entry))
        }
        try store.write(
            HeldInputStore.name(writer: writer),
            HeldInputContents(mode: HeldInputContents.live, writer: writer, records: records))
    }

    private func lookup(_ entry: HeldEntry) -> AppIdentity {
        let key = Key(pid: entry.pid, startMs: entry.startMs)
        if let cached = lock.withLock({ known[key] }) { return cached }
        let found = identity(entry.pid) ?? AppIdentity(bundle: nil, launchMs: nil)
        lock.withLock { known[key] = found }
        return found
    }
}

/// F065 (ADR 0017): the same hardened run-dir file I/O for other files of the client, with the name rule as
/// a parameter. It reuses `openDirectory()` (ours, 0700, no symlink) and the same read checks (regular
/// file, ours, 0600, one link, bounded size). Writes also `fsync` before the rename.
extension HeldInputStore {
    public enum RawRead: Equatable, Sendable {
        case missing
        case invalid
        case data(Data)
    }

    /// The names in the directory that pass `isName`, sorted; empty when the directory is missing or unsafe.
    public func rawNames(matching isName: (String) -> Bool) -> [String] {
        guard let dirFD = try? openDirectory() else { return [] }
        defer { close(dirFD) }
        guard let all = try? FileManager.default.contentsOfDirectory(atPath: directory) else { return [] }
        return all.filter(isName).sorted()
    }

    public func rawRead(_ name: String, maxBytes: Int, isName: (String) -> Bool) -> RawRead {
        guard isName(name), let dirFD = try? openDirectory() else { return .invalid }
        defer { close(dirFD) }
        let fd = openat(dirFD, name, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK)
        if fd < 0 { return errno == ENOENT ? .missing : .invalid }
        defer { close(fd) }
        var info = stat()
        guard fstat(fd, &info) == 0, info.st_mode & S_IFMT == S_IFREG, info.st_uid == getuid(),
            info.st_mode & 0o7777 == 0o600, info.st_nlink == 1, info.st_size <= maxBytes
        else { return .invalid }
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        while true {
            let count = Darwin.read(fd, &buffer, buffer.count)
            if count < 0 {
                if errno == EINTR { continue }
                return .invalid
            }
            if count == 0 { break }
            data.append(contentsOf: buffer[0..<count])
            if data.count > maxBytes { return .invalid }
        }
        return .data(data)
    }

    /// Writes `data` to `name` atomically: stale temp unlinked, `O_EXCL`, 0600, `fsync`, `renameat`.
    public func rawWrite(_ name: String, _ data: Data, isName: (String) -> Bool) throws(StoreError) {
        guard isName(name) else { throw .unsafeDirectory }
        let dirFD = try openDirectory()
        defer { close(dirFD) }
        let temp = name + ".tmp"
        unlinkat(dirFD, temp, 0)
        let fd = openat(dirFD, temp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0o600)
        guard fd >= 0 else { throw .io(errno: errno) }
        var failure: Int32 = fchmod(fd, 0o600) == 0 ? 0 : errno
        if failure == 0 {
            failure = data.withUnsafeBytes { raw -> Int32 in
                var offset = 0
                while offset < raw.count {
                    let written = Darwin.write(fd, raw.baseAddress! + offset, raw.count - offset)
                    if written < 0 {
                        if errno == EINTR { continue }
                        return errno
                    }
                    offset += written
                }
                return 0
            }
        }
        if failure == 0, fsync(fd) != 0 { failure = errno }
        close(fd)
        if failure == 0, renameat(dirFD, temp, dirFD, name) != 0 { failure = errno }
        if failure != 0 {
            unlinkat(dirFD, temp, 0)
            throw .io(errno: failure)
        }
    }

    /// Removes `name` (a missing file is fine).
    public func rawDelete(_ name: String, isName: (String) -> Bool) throws(StoreError) {
        guard isName(name) else { throw .unsafeDirectory }
        let dirFD = try openDirectory()
        defer { close(dirFD) }
        if unlinkat(dirFD, name, 0) != 0, errno != ENOENT { throw .io(errno: errno) }
    }
}
