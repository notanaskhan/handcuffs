/// F154 (docs/sprints/F154.md § 0.2, S3, S5): the only producer of routing.toml bytes (G-S1). The planner gets
/// the chosen provider and model (plus `base_url` / `allow_custom_host` only when an address was typed);
/// decisions stay offline heuristics (no `[decisions]` table) and speech stays on this Mac (`[stt]` on_device).
/// Never a key, a key env name, `send_key_locally` or a mode.
///
/// No value ever needs escaping: the choice is re-validated here, so a model or URL that skipped
/// `ModelChoice.make` (or holds `"`, `\`, `#`, `[`, `]`, a quote or a control character) gives nil, not a file.
public enum RoutingRender {
    public static let header =
        "# Written by handcuffs model setup. Edits here are replaced the next time you save in the app."

    public static func render(_ choice: ModelChoice) -> [UInt8]? {
        let typed = choice.address?.url ?? ""
        guard
            case .success(let checked) = ModelChoice.make(
                provider: choice.provider.id, model: choice.model, address: typed),
            checked == choice
        else { return nil }
        // The one bracket allowed anywhere is the loopback host `[::1]` (item 4).
        let values = [
            choice.provider.id, choice.model, typed.replacingOccurrences(of: "://[::1]", with: "://h"),
        ]
        guard values.allSatisfy({ $0.isEmpty || safe($0) }) else { return nil }
        var lines = [
            header, "[planner]", "provider = \"\(choice.provider.id)\"", "model = \"\(choice.model)\"",
        ]
        if let address = choice.address { lines.append("base_url = \"\(address.url)\"") }
        if choice.customHost { lines.append("allow_custom_host = true") }
        lines += ["", "[stt]", "provider = \"on_device\""]
        return Array((lines.joined(separator: "\n") + "\n").utf8)
    }

    static func safe(_ value: String) -> Bool {
        value.unicodeScalars.allSatisfy { scalar in
            (0x21...0x7e).contains(scalar.value) && !"\"\\#[]'".unicodeScalars.contains(scalar)
        }
    }
}
