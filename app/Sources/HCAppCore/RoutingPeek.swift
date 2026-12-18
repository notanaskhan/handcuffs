import Darwin

/// F154 D2 (a) (docs/sprints/F154.md § 0.4): the read-only, fd-checked look at routing.toml that the key source
/// uses when no setup was saved in the app. It never creates anything; any doubt about the folder or the file
/// is a refusal, which the resolver turns into "no key".
public enum PeekResult: Sendable, Equatable {
    case missing
    case bytes([UInt8])
    case refused(OwnedProblem)
}

public enum RoutingPeek {
    public static func peek(_ location: RoutingLocation, files: SetupFiles) -> PeekResult {
        let (folder, missing) = Owned.openFolder(location, files)
        guard let folder else { return missing ? .missing : .refused(.notOwned) }
        defer { close(folder) }
        let (bytes, problem) = Owned.readFile(folder, files)
        if let problem { return .refused(problem) }
        return bytes.map(PeekResult.bytes) ?? .missing
    }
}
