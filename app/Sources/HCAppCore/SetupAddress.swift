import Foundation

/// F154 (docs/sprints/F154.md § 0.3, § 0.5, items 3–5): a typed base URL, normalised the way httpx reads it
/// (scheme and host lowercased, an IDN host in punycode, a default port dropped) and refused when the brain's
/// `http_common.check_base_url` would refuse it, or when it holds anything that would need escaping in TOML.
/// The app is stricter than the brain on purpose (`%`, a trailing dot, IPv6 other than `[::1]`, quotes, spaces,
/// leading-zero ports): the shared vectors (tests/golden/routing_setup/vectors.json) mark each such case.
public enum AddressRefusal: String, Error, Sendable, Equatable {
    case tooLong, badCharacter, percent, scheme, host, trailingDot, ipv6, port, credentials, queryOrFragment
    case httpRemote
}

public struct SetupAddress: Sendable, Equatable {
    public let scheme: String
    /// ASCII only: punycode for an IDN host; `::1` for the bracketed loopback.
    public let host: String
    public let port: String?
    public let path: String

    init(scheme: String, host: String, port: String?, path: String) {
        self.scheme = scheme
        self.host = host
        self.port = port
        self.path = path
    }

    public static let maxLength = 300
    /// `http_common.LOCAL_HOSTS`.
    public static let localHosts: Set<String> = ["localhost", "127.0.0.1", "::1"]
    static let pathCharacters = Set(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._~!$&()*+,;=:/-")
    static let hostCharacters = Set("abcdefghijklmnopqrstuvwxyz0123456789.-")

    public var isLocal: Bool { Self.localHosts.contains(host) }

    public var url: String {
        scheme + "://" + (host == "::1" ? "[::1]" : host) + (port.map { ":" + $0 } ?? "") + path
    }

    public static func normalise(_ raw: String) -> Result<SetupAddress, AddressRefusal> {
        let text = raw.trimmingCharacters(in: CharacterSet(charactersIn: " \t"))
        guard text.utf8.count <= maxLength else { return .failure(.tooLong) }
        if text.contains("%") { return .failure(.percent) }
        if text.contains("@") { return .failure(.credentials) }
        if text.contains("?") || text.contains("#") { return .failure(.queryOrFragment) }
        for scalar in text.unicodeScalars where scalar.value < 0x21 || scalar.value == 0x7f {
            return .failure(.badCharacter)
        }
        if text.contains(where: { "\"\\'".contains($0) }) { return .failure(.badCharacter) }
        let lower = text.lowercased()
        let scheme: String
        if lower.hasPrefix("https://") {
            scheme = "https"
        } else if lower.hasPrefix("http://") {
            scheme = "http"
        } else {
            return .failure(.scheme)
        }
        let rest = String(text.dropFirst(scheme.count + 3))
        let authority = String(rest.prefix { $0 != "/" })
        let path = String(rest.dropFirst(authority.count))
        guard path.allSatisfy({ pathCharacters.contains($0) }) else { return .failure(.badCharacter) }
        let parsed: (host: String, port: String?)
        switch split(authority) {
        case .failure(let refusal): return .failure(refusal)
        case .success(let pair): parsed = pair
        }
        var port = parsed.port
        if let given = port {
            guard (1...5).contains(given.count), given.allSatisfy(\.isASCII), given.allSatisfy(\.isNumber),
                given.first != "0", let value = Int(given), (1...65535).contains(value)
            else { return .failure(.port) }
            if (scheme == "https" && value == 443) || (scheme == "http" && value == 80) { port = nil }
        }
        let address = SetupAddress(scheme: scheme, host: parsed.host, port: port, path: path)
        if scheme == "http" && !address.isLocal { return .failure(.httpRemote) }
        return .success(address)
    }

    /// Host and port from the authority; the host lowercased and in ASCII.
    static func split(_ authority: String) -> Result<(host: String, port: String?), AddressRefusal> {
        if authority.hasPrefix("[") {
            guard authority.hasPrefix("[::1]") else { return .failure(.ipv6) }
            let tail = authority.dropFirst(5)
            if tail.isEmpty { return .success(("::1", nil)) }
            guard tail.first == ":" else { return .failure(.ipv6) }
            return .success(("::1", String(tail.dropFirst())))
        }
        if authority.contains("[") || authority.contains("]") { return .failure(.ipv6) }
        let parts = authority.split(separator: ":", maxSplits: 1, omittingEmptySubsequences: false)
        let port = parts.count == 2 ? String(parts[1]) : nil
        switch asciiHost(String(parts[0])) {
        case .failure(let refusal): return .failure(refusal)
        case .success(let host): return .success((host, port))
        }
    }

    /// Lowercased, IDNA-converted (Foundation's `URLComponents.encodedHost`, macOS 13+), then checked.
    static func asciiHost(_ given: String) -> Result<String, AddressRefusal> {
        var host = given
        if host.unicodeScalars.contains(where: { !$0.isASCII }) {
            var components = URLComponents()
            components.host = host
            guard let encoded = components.encodedHost else { return .failure(.host) }
            host = encoded
        }
        host = host.lowercased()
        guard !host.isEmpty, host.count <= 253 else { return .failure(.host) }
        if host.hasSuffix(".") { return .failure(.trailingDot) }
        guard host.allSatisfy({ hostCharacters.contains($0) }) else { return .failure(.host) }
        guard !host.hasPrefix("."), !host.contains("..") else { return .failure(.host) }
        return .success(host)
    }
}
