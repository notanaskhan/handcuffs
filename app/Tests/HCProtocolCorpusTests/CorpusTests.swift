import Foundation
import HCProtocol
import Testing

/// Differential corpus from tools/gen_protocol_corpus.py (written by `make test-client`). Swift must give
/// jsonschema's verdict on every line and Python's canonical bytes on every accepted line, and reject each
/// invalid fixture at the schema stage with a (keyword, pointer) jsonschema also reports.
enum Corpus {
    static let build = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent(".build")
    static let repo = build.deletingLastPathComponent().deletingLastPathComponent()
    static let missing = "missing generated corpus: run `make test-client` (tools/gen_protocol_corpus.py)"

    struct Row: Sendable {
        let line: Data
        let accept: Bool
        let canonical: Data?
        let label: String
    }

    static let rows: [Row]? = {
        guard let data = try? Data(contentsOf: build.appendingPathComponent("protocol-corpus.jsonl")) else {
            return nil
        }
        return data.split(separator: 0x0A).map { raw in
            guard case .object(let row)? = try? StrictJSON.parse(Data(raw)),
                case .string(let line)? = row["line"], case .string(let expect)? = row["expect"],
                case .string(let label)? = row["case"]
            else { return Row(line: Data(), accept: true, canonical: nil, label: "unreadable corpus row") }
            let canonical: Data? =
                if case .string(let text)? = row["canonical"] { Data(text.utf8) } else { nil }
            return Row(line: Data(line.utf8), accept: expect == "accept", canonical: canonical, label: label)
        }
    }()

    static let expectations: JSONObject? = {
        guard let data = try? Data(contentsOf: build.appendingPathComponent("protocol-invalid-expect.json")),
            case .object(let object)? = try? StrictJSON.parse(data)
        else { return nil }
        return object
    }()
}

@Suite struct CorpusTests {
    static let shards = 0..<8

    @Test(arguments: shards)
    func verdictsAndCanonicalBytesMatchPython(_ shard: Int) throws {
        let rows = try #require(Corpus.rows, Comment(rawValue: Corpus.missing))
        #expect(rows.count > 10_000)
        var mismatches: [String] = []
        for (index, row) in rows.enumerated() where index % Self.shards.count == shard {
            do {
                let encoded = try HCMessage.decode(line: row.line).encodeCanonical()
                if !row.accept {
                    mismatches.append("\(row.label): Swift accepts, schema rejects")
                } else if encoded != row.canonical {
                    mismatches.append("\(row.label): canonical bytes differ")
                }
            } catch {
                if row.accept { mismatches.append("\(row.label): Swift rejects (\(error)), schema accepts") }
            }
        }
        #expect(mismatches.isEmpty, "\(mismatches.count) mismatches: \(mismatches.prefix(20))")
    }

    @Test func invalidFixturesFailAtTheSchemaStageForAReasonJsonschemaGives() throws {
        let expectations = try #require(Corpus.expectations, Comment(rawValue: Corpus.missing))
        let fixtures = Corpus.repo.appendingPathComponent("protocol/fixtures")
        var checked = 0
        for directory in ["invalid", "envelope/invalid"] {
            let folder = fixtures.appendingPathComponent(directory)
            let names = try FileManager.default.contentsOfDirectory(atPath: folder.path).filter {
                $0.hasSuffix(".json")
            }
            for name in names.sorted() {
                let key = "\(directory)/\(name.replacingOccurrences(of: ".json", with: ""))"
                guard case .array(let pairs)? = expectations[key] else {
                    Issue.record("\(key): no expectation (rerun make test-client)")
                    continue
                }
                let data = try Data(contentsOf: folder.appendingPathComponent(name))
                let error: HCProtocolError? = { () -> HCProtocolError? in
                    do {
                        if directory == "invalid" {
                            _ = try HCMessage.decode(line: data)
                        } else {
                            try HCSchema.validateEnvelope(data)
                        }
                        return nil
                    } catch { return error as? HCProtocolError }
                }()
                let reported = JSONValue.array([
                    .string(error?.keyword ?? "-"), .string(error?.pointer ?? "-"),
                ])
                #expect(error?.stage == .schema, "\(key)")
                #expect(
                    pairs.contains(reported), "\(key): \(error.map(String.init(describing:)) ?? "accepted")")
                checked += 1
            }
        }
        #expect(checked == expectations.count)
    }
}
