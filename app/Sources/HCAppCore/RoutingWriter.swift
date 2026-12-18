import Darwin
import Dispatch

/// F154 (docs/sprints/F154.md § 0.9, S4): the only writer of routing.toml (G-S1), mirroring the brain's
/// `owned_file.write_atomic` so the brain's reader accepts what it writes.
///
/// - The folder is created 0700 if missing, then opened `O_DIRECTORY|O_NOFOLLOW` and checked through that
///   descriptor (ours, not group/world-writable, no ACL).
/// - One writer: never on the main queue, and `flock(LOCK_EX|LOCK_NB)` on the folder for the whole write
///   (a second app instance gets `.busy`).
/// - An existing destination must be a plain file of ours (≤ 64 KiB); if its bytes aren't the last rendering
///   the app saved, the user must confirm the replace first.
/// - A temp file `.routing.<hex>.tmp` (`O_CREAT|O_EXCL|O_NOFOLLOW`, then `fchmod 0600`), fully written and
///   fsynced, is renamed over the destination (`renameat`), then the folder is fsynced. A failure before the
///   rename removes the temp file and leaves the old file as it was. `afterRename` runs right after the rename,
///   before the folder sync's result is known (item 9).
public enum WriteRefusal: Error, Sendable, Equatable {
    case folderUnsafe
    case notOwned
    case notPlainFile
    case tooLarge
    case busy
    case failed
}

public enum WriteOutcome: Sendable, Equatable {
    case written
    case writtenUnsynced
    case needsConfirm
    case refused(WriteRefusal)
}

public final class RoutingWriter: @unchecked Sendable {
    let location: RoutingLocation
    let files: SetupFiles
    /// Seams for the failure tests; production uses the real calls.
    var writeAll: (Int32, [UInt8]) -> Bool = RoutingWriter.realWriteAll
    var syncFolder: (Int32) -> Bool = { fsync($0) == 0 }

    public init(location: RoutingLocation, files: SetupFiles = RealSetupFiles()) {
        self.location = location
        self.files = files
    }

    public func write(
        _ bytes: [UInt8], lastSaved: [UInt8]?, confirmed: Bool = false, afterRename: () -> Void
    ) -> WriteOutcome {
        dispatchPrecondition(condition: .notOnQueue(.main))
        guard let folder = ensureFolder() else { return .refused(.folderUnsafe) }
        defer { close(folder) }
        guard flock(folder, LOCK_EX | LOCK_NB) == 0 else { return .refused(.busy) }
        defer { flock(folder, LOCK_UN) }
        switch destination(folder) {
        case .failure(let refusal): return .refused(refusal)
        case .success(let existing):
            if let existing, existing != bytes, existing != lastSaved, !confirmed { return .needsConfirm }
        }
        let temp = ".routing.\(Self.hex()).tmp"
        let fd = openat(folder, temp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0o600)
        guard fd >= 0 else { return .refused(.failed) }  // the name was taken: never ours to remove
        let written = fchmod(fd, 0o600) == 0 && writeAll(fd, bytes) && fsync(fd) == 0
        close(fd)
        guard written, renameat(folder, temp, folder, RoutingLocation.fileName) == 0 else {
            unlinkat(folder, temp, 0)
            return .refused(.failed)
        }
        afterRename()
        return syncFolder(folder) ? .written : .writtenUnsynced
    }

    /// The checked folder, made 0700 if missing; nil when it can't be made or isn't ours.
    private func ensureFolder() -> Int32? {
        let base = open(location.base, Owned.dirFlags)
        guard base >= 0 else { return nil }
        defer { close(base) }
        let made = mkdirat(base, RoutingLocation.folderName, 0o700) == 0
        let folder = openat(base, RoutingLocation.folderName, Owned.dirFlags)
        guard folder >= 0 else { return nil }
        if made { fchmod(folder, 0o700) }
        guard Owned.check(folder, files, regular: false) == nil else {
            close(folder)
            return nil
        }
        return folder
    }

    /// The existing file's bytes (nil: none), or why it may not be replaced.
    private func destination(_ folder: Int32) -> Result<[UInt8]?, WriteRefusal> {
        var info = stat()
        if fstatat(folder, RoutingLocation.fileName, &info, AT_SYMLINK_NOFOLLOW) != 0 {
            return errno == ENOENT ? .success(nil) : .failure(.failed)
        }
        guard info.st_mode & S_IFMT == S_IFREG else { return .failure(.notPlainFile) }
        let (bytes, problem) = Owned.readFile(folder, files)
        switch problem {
        case .none: return .success(bytes)
        case .notOwned: return .failure(.notOwned)
        case .notPlainFile: return .failure(.notPlainFile)
        case .tooLarge: return .failure(.tooLarge)
        case .unreadable: return .failure(.failed)
        }
    }

    static func realWriteAll(_ fd: Int32, _ bytes: [UInt8]) -> Bool {
        var offset = 0
        while offset < bytes.count {
            let count = bytes[offset...].withUnsafeBytes { Darwin.write(fd, $0.baseAddress, $0.count) }
            if count <= 0 { return false }
            offset += count
        }
        return true
    }

    static func hex() -> String {
        var raw = [UInt8](repeating: 0, count: 8)
        arc4random_buf(&raw, raw.count)
        return raw.map {
            String($0, radix: 16).count == 1 ? "0" + String($0, radix: 16) : String($0, radix: 16)
        }
        .joined()
    }
}
