/// The manual check's stt_tail line (F094 Rev 2 item 3): runs split by how they ended, because the spec
/// § 7 target rests on the release path and the endpoint is only a fallback. Numbers only.
enum SttTailSummary {
    static let bias = "(understated by up to one chunk plus input latency)"

    static func line(_ runs: [(endpointed: Bool, sttTailMs: Int64?)]) -> String {
        func list(_ endpointed: Bool) -> String {
            let values = runs.filter { $0.endpointed == endpointed }.map {
                $0.sttTailMs.map(String.init) ?? "-"
            }
            return values.isEmpty ? "-" : values.joined(separator: " ")
        }
        return "stt_tail_ms endpointed: \(list(true)) | released: \(list(false)) \(bias)"
    }
}
