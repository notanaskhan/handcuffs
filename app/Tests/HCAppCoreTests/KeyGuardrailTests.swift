import Foundation
import Testing

/// F107 guardrails (docs/sprints/F107.md § 5.3, Rev 2 R1/R2/R6/R7/R10): source scans with planted meta tests.
/// Patterns are built by concatenation so this file never matches its own scans.
@Suite struct KeyGuardrailTests {
    typealias File = AppSources.File

    static let appTargets = ["HCAppCore", "HCAppUI", "HCMenuBar"]
    static let keyFiles: Set<String> = [
        "HCAppCore/ProviderKeys.swift", "HCAppCore/KeyStore.swift", "HCAppCore/KeychainQueries.swift",
        realFile, "HCAppCore/KeySource.swift", "HCAppCore/SessionHostSpawn.swift",
        // F154 (§ 6.4): the entered key's holder and everything that handles it or the routed set.
        "HCAppCore/SecretText.swift", "HCAppCore/ModelSetupModel.swift", "HCAppCore/SetupStore.swift",
        "HCAppCore/RoutedProviders.swift",
    ]
    static let keychainSymbols = [
        "Sec" + "ItemAdd", "Sec" + "ItemCopyMatching", "Sec" + "ItemUpdate", "Sec" + "ItemDelete",
        "kSec" + "Class", "import " + "Security",
    ]
    static let realName = "Real" + "Keychain"
    static let realFile = "HCAppCore/" + realName + ".swift"
    static let realBackend = realName + "("
    /// F154 (R-A): one store, shared with model setup (resetDenials), and only the routed provider's key.
    static let storeLine = "let keyStore = KeyStore(backend: " + realBackend + "))"
    static let wiring = "keys: KeychainKeySource(store: keyStore, routed: setup.resolver)"

    // --- G-K1: one Security importer ------------------------------------------------------------------------

    static func gk1(_ files: [File]) -> [String] {
        files.filter { $0.path != realFile }.flatMap { file in
            (keychainSymbols + ["Sec" + "Item"]).filter { file.code.contains($0) }.map {
                "\(file.path): names \($0). Fix: keychain calls live in \(realFile); everything else uses KeyStore"
            }
        }
    }

    // --- G-K2: one reveal site (Sources only) ---------------------------------------------------------------

    static func gk2(_ files: [File]) -> [String] {
        var out: [String] = []
        for file in files {
            let reveals = file.code.components(separatedBy: ".with" + "CString").count - 1
            if reveals > 0 && file.path != "HCAppCore/SessionSpec.swift" {
                out.append(
                    "\(file.path): reveals a key. Fix: a key leaves ProviderKey only into the brain's envp (F107 K1)"
                )
            }
            let envp = file.code.components(separatedBy: ".with" + "Envp").count - 1
            if envp > 0 && file.path != "HCAppCore/RealSpawnLauncher.swift" {
                out.append(
                    "\(file.path): builds envp. Fix: only RealSpawnLauncher builds the brain's envp (F107 K1)"
                )
            }
            if file.path == "HCAppCore/RealSpawnLauncher.swift" {
                if file.code.contains(".str" + "ings") {
                    out.append(
                        "\(file.path): uses the redacted strings. Fix: envp comes from withEnvp only (F107 R7)"
                    )
                }
                if envp == 0 {
                    out.append("\(file.path): no withEnvp. Fix: envp comes from withEnvp only (F107 R7)")
                }
            }
        }
        return out
    }

    // --- G-K3: no output in key files (R10) -----------------------------------------------------------------

    static let banned = [
        "print(", "debugPrint(", "dump(", "fputs(", "FileHandle", "NSLog", "os_log", "Logger(", "os.Logger",
        "FileManager", "write(to", "UserDefaults", "AppText", "String(describing:", "String(reflecting:",
    ]
    static let checks = [
        "assert(", "assertionFailure(", "precondition(", "preconditionFailure(", "fatalError(",
    ]

    static func gk3(_ files: [File]) -> [String] {
        var out: [String] = []
        for file in files where keyFiles.contains(file.path) {
            for token in banned where file.code.contains(token) {
                out.append("\(file.path): \(token). Fix: keys are never logged, written or shown (S-11)")
            }
            for line in file.code.split(separator: "\n") {
                let hasCheck = checks.contains {
                    line.contains($0) && !line.contains("dispatchP" + "recondition(")
                }
                if hasCheck && line.contains("\\(") {
                    out.append(
                        "\(file.path): interpolated check message. Fix: use a string literal (F107 R10)")
                }
            }
        }
        return out
    }

    // --- G-K5: tests never touch the real keychain (R1) -----------------------------------------------------

    static func gk5(tests: [File], sources: [File]) -> [String] {
        var out: [String] = []
        for file in tests {
            for symbol in keychainSymbols where file.code.contains(symbol) {
                out.append(
                    "\(file.path): \(symbol). Fix: tests use FakeKeychain; only AppDelegate builds \(realName) (F107 R1)"
                )
            }
            // L1: any spelling (`Name(`, `.init()`, a type annotation, a factory).
            if mentions(file.code) > 0 {
                out.append(
                    "\(file.path): names \(realName). Fix: tests use FakeKeychain; only AppDelegate builds it (F107 R1)"
                )
            }
        }
        for file in sources where file.path != realFile && mentions(file.code) > 0 {
            let allowed = file.path == "HCMenuBar/AppDelegate.swift" && mentions(file.code) == 1
            if !allowed {
                out.append(
                    "\(file.path): names \(realName). Fix: only AppDelegate builds \(realName), once (F107 R1)"
                )
            }
        }
        return out
    }

    /// Whole-identifier uses of the real backend's name (so `…Like` or `Fake…` names don't count).
    static func mentions(_ code: String) -> Int {
        let pattern = "(?<![A-Za-z0-9_])" + realName + "(?![A-Za-z0-9_])"
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return Int.max }
        return regex.numberOfMatches(in: code, range: NSRange(code.startIndex..., in: code))
    }

    // --- G-K6: production wiring (R2) -----------------------------------------------------------------------

    static func gk6(_ sources: [File]) -> [String] {
        var out: [String] = []
        let delegate = sources.first { $0.path == "HCMenuBar/AppDelegate.swift" }
        if !(delegate?.code.contains(wiring) ?? false) || !(delegate?.code.contains(storeLine) ?? false) {
            out.append(
                "AppDelegate: no Keychain key source. Fix: the app's SessionHost must read keys from the Keychain (F107 R2)"
            )
        }
        for file in sources {
            for call in calls(of: "SessionHost(", in: file.code) where !call.contains("keys:") {
                out.append(
                    "\(file.path): SessionHost without keys:. Fix: pass the Keychain key source (F107 R2)")
            }
            if file.path == "HCMenuBar/AppDelegate.swift" {
                let hosts = calls(of: "SessionHost(", in: file.code)
                if hosts.count != 1 || !(hosts.first?.contains(wiring) ?? false) {
                    out.append("AppDelegate: SessionHost( must take \(wiring) (F107 R2)")
                }
            }
        }
        return out
    }

    /// The argument text of each `name(` call (balanced parentheses).
    static func calls(of name: String, in code: String) -> [String] {
        var out: [String] = []
        var rest = code[...]
        while let range = rest.range(of: name) {
            var depth = 1
            var index = range.upperBound
            while index < rest.endIndex && depth > 0 {
                if rest[index] == "(" { depth += 1 }
                if rest[index] == ")" { depth -= 1 }
                index = rest.index(after: index)
            }
            out.append(String(rest[range.upperBound..<index]))
            rest = rest[index...]
        }
        return out
    }

    static func testFiles() throws -> [File] {
        let dir = AppSources.root.appendingPathComponent("../Tests").standardizedFileURL
        var out: [File] = []
        let walker = FileManager.default.enumerator(atPath: dir.path)
        while let name = walker?.nextObject() as? String {
            guard name.hasSuffix(".swift") else { continue }
            let text = try String(contentsOf: dir.appendingPathComponent(name), encoding: .utf8)
            out.append(File(path: name, code: text))  // comments included: stricter
        }
        return out
    }

    // --- the real tree --------------------------------------------------------------------------------------

    @Test func theRealSourcesPassEveryKeyGuardrail() throws {
        let sources = try AppSources.files(in: Self.appTargets)
        let tests = try Self.testFiles()
        #expect(tests.count >= 20)
        #expect(Self.keyFiles.isSubset(of: Set(sources.map(\.path))))
        let found =
            Self.gk1(sources) + Self.gk2(sources) + Self.gk3(sources)
            + Self.gk5(tests: tests, sources: sources)
            + Self.gk6(sources)
        #expect(found.isEmpty, "\(found)")
    }

    // --- planted meta tests ---------------------------------------------------------------------------------

    @Test func plantedViolationsAreCaught() {
        let launcher = File(path: "HCAppCore/RealSpawnLauncher.swift", code: "x.withEnvp { }")
        let spec = File(path: "HCAppCore/SessionSpec.swift", code: "key.withCString { }")
        #expect(Self.gk1([launcher, spec]).isEmpty && Self.gk2([launcher, spec]).isEmpty)
        #expect(
            !Self.gk1([File(path: "HCAppCore/KeyStore.swift", code: "Sec" + "ItemCopyMatching(q, &r)")])
                .isEmpty)
        #expect(!Self.gk2([File(path: "HCAppCore/TaskBarModel.swift", code: "k.withCString { }")]).isEmpty)
        #expect(!Self.gk2([File(path: "HCAppCore/SessionHost.swift", code: "spec.env.withEnvp { }")]).isEmpty)
        // mutant 20: the launcher builds envp from the redacted strings
        #expect(
            !Self.gk2([File(path: "HCAppCore/RealSpawnLauncher.swift", code: "spec.env.str" + "ings.map")])
                .isEmpty)
        #expect(!Self.gk3([File(path: "HCAppCore/KeyStore.swift", code: "print(key)")]).isEmpty)  // mutant 17
        #expect(!Self.gk3([File(path: "HCAppCore/KeySource.swift", code: "debugPrint(keys)")]).isEmpty)
        #expect(
            !Self.gk3([File(path: "HCAppCore/KeyStore.swift", code: "precondition(ok, \"bad \\(key)\")")])
                .isEmpty)
        #expect(Self.gk3([File(path: "HCAppCore/KeyStore.swift", code: "precondition(ok, \"bad\")")]).isEmpty)
        // Not a key file:
        #expect(Self.gk3([File(path: "HCAppCore/TaskBarModel.swift", code: "print(x)")]).isEmpty)
    }

    @Test func aTestThatNamesTheRealBackendIsCaught() {  // mutant 29
        let real = File(path: Self.realFile, code: "public struct " + Self.realName + " {}")
        let delegate = File(path: "HCMenuBar/AppDelegate.swift", code: Self.storeLine)
        #expect(Self.gk5(tests: [], sources: [real, delegate]).isEmpty)
        #expect(
            !Self.gk5(
                tests: [File(path: "X/T.swift", code: "let k = " + Self.realBackend + ")")], sources: []
            ).isEmpty)
        #expect(
            !Self.gk5(tests: [File(path: "X/T.swift", code: "Sec" + "ItemCopyMatching(q, &r)")], sources: [])
                .isEmpty)
        let second = File(path: "HCAppCore/Other.swift", code: "let k = " + Self.realBackend + ")")
        #expect(!Self.gk5(tests: [], sources: [real, delegate, second]).isEmpty)
    }

    /// L1 (security review): any use of the real backend's name, not only `Name(`, is caught in tests and in
    /// sources other than its own file and AppDelegate.
    @Test(arguments: [
        ".init()", "", ".make()",
    ])
    func everySpellingOfTheRealBackendIsCaught(_ tail: String) {
        let name = Self.realName
        let spellings = [
            "let k = " + name + tail, "let b: " + name + " = .init()", "let f = " + name + ".shared",
        ]
        for code in spellings {
            #expect(!Self.gk5(tests: [File(path: "X/T.swift", code: code)], sources: []).isEmpty, "\(code)")
            let other = File(path: "HCAppCore/Other.swift", code: code)
            #expect(!Self.gk5(tests: [], sources: [other]).isEmpty, "\(code)")
        }
        #expect(
            Self.gk5(tests: [File(path: "X/T.swift", code: "let k = " + name + "Like()")], sources: [])
                .isEmpty)
    }

    @Test func anAppWithoutTheKeychainSourceIsCaught() {  // mutant 19
        let good = File(
            path: "HCMenuBar/AppDelegate.swift",
            code: Self.storeLine + "\nlet host = SessionHost(queue: .main, " + Self.wiring + ", x: 1)")
        #expect(Self.gk6([good]).isEmpty)
        let empty = File(
            path: "HCMenuBar/AppDelegate.swift", code: "let host = SessionHost(queue: .main, keys: NoKeys())")
        #expect(!Self.gk6([empty]).isEmpty)
        let omitted = File(path: "HCMenuBar/AppDelegate.swift", code: "let host = SessionHost(queue: .main)")
        #expect(!Self.gk6([omitted]).isEmpty)
        let elsewhere = File(path: "HCAppCore/Other.swift", code: "SessionHost(queue: q)")
        #expect(!Self.gk6([good, elsewhere]).isEmpty)
        let everyKey = File(  // F154 mutant 1/2: a source without the routed set
            path: "HCMenuBar/AppDelegate.swift",
            code: Self.storeLine + "\nlet host = SessionHost(keys: KeychainKeySource(store: keyStore))")
        #expect(!Self.gk6([everyKey]).isEmpty)
    }
}
