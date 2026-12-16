import Foundation

/// Why a line was rejected. Carries only the stage, a JSON pointer built from schema property names and
/// array indices, and a keyword. Never a value: hello/hello_ok carry secrets, and errors get logged.
public struct HCProtocolError: Error, Sendable, Equatable, CustomStringConvertible, LocalizedError {
    public enum Stage: String, Sendable {
        /// Bytes are not one strict JSON value (StrictJSON) or the line framing is wrong.
        case parse
        /// The value breaks the protocol schema (SchemaValidator).
        case schema
        /// The typed model could not be built or written (should not happen after the schema stage).
        case model
    }

    public let stage: Stage
    /// RFC 6901 pointer to the failing instance; empty for the root. Parse errors always use the root.
    public let pointer: String
    /// JSON Schema keyword (schema stage) or a fixed problem name (parse/model stage).
    public let keyword: String

    public init(stage: Stage, pointer: String = "", keyword: String) {
        self.stage = stage
        self.pointer = pointer
        self.keyword = keyword
    }

    public var description: String {
        "HCProtocol \(stage.rawValue) error at \(pointer.isEmpty ? "/" : pointer): \(keyword)"
    }

    public var errorDescription: String? { description }
}

/// One step in a JSON pointer: an object key from the schema, or an array index.
enum PathComponent: Sendable {
    case key(String)
    case index(Int)
}

func jsonPointer(_ path: [PathComponent]) -> String {
    path.map { component in
        switch component {
        case .key(let key):
            "/" + key.replacingOccurrences(of: "~", with: "~0").replacingOccurrences(of: "/", with: "~1")
        case .index(let index): "/\(index)"
        }
    }.joined()
}
