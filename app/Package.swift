// swift-tools-version: 6.1
// handcuffs client (plan.md section 2.2). Targets are added with their features.
import PackageDescription

let package = Package(
    name: "handcuffs",
    platforms: [.macOS("26.0")],
    targets: [
        // Schema/ is a byte-for-byte copy of protocol/schema (tests/contract/test_swift_schema_copy.py).
        .target(name: "HCProtocol", resources: [.copy("Schema")]),
        .testTarget(name: "HCProtocolTests", dependencies: ["HCProtocol"]),
        // Needs app/.build/protocol-corpus.jsonl from tools/gen_protocol_corpus.py (make test-client).
        .testTarget(name: "HCProtocolCorpusTests", dependencies: ["HCProtocol"]),
    ]
)
