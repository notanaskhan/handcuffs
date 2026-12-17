import Foundation
import Testing

@testable import HCAppCore

/// F107 § 0.1–0.3, K7, mutants 7/21/22: the exact dictionaries the real backend hands the keychain. Built by a
/// pure static function; nothing here constructs the real backend or calls the keychain (G-K5). Keys are compared
/// by their raw CFString values (printed from the 27.3 SDK constants on 2026-12-18): class = "class",
/// generic password = "genp", service = "svce", account = "acct", return data = "r_Data", return attributes =
/// "r_Attributes", match limit = "m_Limit" ("m_LimitOne" / "m_LimitAll"), value data = "v_Data". Absent by
/// construction (exact key sets): synchronizable "sync", data protection "nleg", access "acls", group "agrp".
@Suite struct KeychainQueryTests {
    static func keys(_ query: KeychainQuery) -> Set<String> { Set(KeychainDictionaries.build(query).keys) }
    static func string(_ query: KeychainQuery, _ key: String) -> String? {
        KeychainDictionaries.build(query)[key] as? String
    }
    static func flag(_ query: KeychainQuery, _ key: String) -> Bool? {
        KeychainDictionaries.build(query)[key] as? Bool
    }

    @Test func theCountQueryReturnsAttributesOnlyForEveryMatch() {
        let query = KeychainQuery.count(service: "handcuffs-anthropic")
        #expect(Self.keys(query) == ["class", "svce", "r_Attributes", "m_Limit"])
        #expect(Self.string(query, "class") == "genp" && Self.string(query, "svce") == "handcuffs-anthropic")
        #expect(Self.flag(query, "r_Attributes") == true)
        #expect(Self.string(query, "m_Limit") == "m_LimitAll")
    }

    @Test func theDataReadNamesServiceAndAccountAndOneMatch() {
        let query = KeychainQuery.read(service: "handcuffs-anthropic", account: "anaskhan")
        #expect(Self.keys(query) == ["class", "svce", "acct", "r_Data", "m_Limit"])
        #expect(Self.string(query, "acct") == "anaskhan" && Self.flag(query, "r_Data") == true)
        #expect(Self.string(query, "m_Limit") == "m_LimitOne")
    }

    @Test func addSetsNoAccessNoSyncNoDataProtection() {
        let query = KeychainQuery.add(
            service: "handcuffs-gemini", account: "tester", data: Array("abcdefgh".utf8))
        #expect(Self.keys(query) == ["class", "svce", "acct", "v_Data"])
        #expect((KeychainDictionaries.build(query)["v_Data"] as? Data) == Data("abcdefgh".utf8))
    }

    @Test func deleteMatchesTheServiceOnly() {
        #expect(Self.keys(.delete(service: "handcuffs-vllm")) == ["class", "svce"])
    }

    @Test func aQueryNeverDescribesItsData() {
        let query = KeychainQuery.add(
            service: "handcuffs-gemini", account: "tester", data: Array("sekrit-123".utf8))
        for text in [String(describing: query), String(reflecting: query), "\(query)"] {
            #expect(!text.contains("sekrit"))
        }
        var dumped = ""
        dump(query, to: &dumped)
        #expect(!dumped.contains("sekrit"))
    }

    @Test func statusCodesMatchTheSDK() {
        #expect(KeychainDictionaries.codesMatchSDK)
    }
}
