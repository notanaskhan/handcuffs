import Foundation
import Testing

/// F154 guardrails (docs/sprints/F154.md § 6.4): source scans with planted meta tests. Patterns are built by
/// concatenation so this file never matches its own scans.
@Suite struct SetupGuardrailTests {
    typealias File = AppSources.File

    static let targets = ["HCAppCore", "HCAppUI", "HCMenuBar"]
    static let setupFiles: Set<String> = [
        "HCAppCore/ModelCatalog.swift", "HCAppCore/SetupAddress.swift", "HCAppCore/ModelChoice.swift",
        "HCAppCore/RoutingRender.swift", "HCAppCore/SetupFiles.swift", "HCAppCore/RoutingWriter.swift",
        "HCAppCore/RoutingPeek.swift", "HCAppCore/RoutingScan.swift", "HCAppCore/RoutedProviders.swift",
        "HCAppCore/SetupStore.swift", "HCAppCore/SecretText.swift", "HCAppCore/ModelSetupModel.swift",
        "HCAppCore/ModelSetupViewModel.swift", "HCAppCore/AppText+Setup.swift",
        "HCAppUI/ModelSetupPanel.swift", "HCMenuBar/ModelSetupWiring.swift",
    ]
    static let writeOpen = "O_" + "WRONLY"
    static let renderTag = "[plan" + "ner]"
    static let routingName = "routing" + ".toml"

    // --- G-S1: one writer, one renderer, one reader ---------------------------------------------------------

    static func gs1(_ files: [File]) -> [String] {
        var out: [String] = []
        for file in files {
            if file.code.contains(writeOpen) && file.path != "HCAppCore/RoutingWriter.swift"
                && setupFiles.contains(file.path)
            {
                out.append(
                    "\(file.path): opens for writing. Fix: only RoutingWriter writes routing.toml (F154 S4)")
            }
            if file.code.contains("\"" + renderTag) && file.path != "HCAppCore/RoutingRender.swift" {
                out.append(
                    "\(file.path): renders routing. Fix: only RoutingRender produces its bytes (F154 S3)")
            }
            let names = file.code.contains("\"" + routingName + "\"")
            if names && file.path != "HCAppCore/SetupFiles.swift" {
                out.append("\(file.path): names the routing file. Fix: use RoutingLocation (F154 S4)")
            }
        }
        return out
    }

    // --- G-S2: the entered key has no public way out --------------------------------------------------------

    static func gs2(_ files: [File]) -> [String] {
        guard let file = files.first(where: { $0.path == "HCAppCore/SecretText.swift" }) else {
            return ["SecretText.swift missing. Fix: the entered key lives in SecretText (F154 § 0.6)"]
        }
        var out: [String] = []
        for line in file.code.split(separator: "\n") where line.contains("public") {
            if line.contains("-> String") || line.contains("-> [UInt8]") || line.contains("var value")
                || line.contains("let value")
            {
                out.append(
                    "SecretText: public reveal `\(line)`. Fix: only save(into:) consumes it (F154 G-S2)")
            }
        }
        for other in files where other.path != "HCAppCore/SecretText.swift" {
            if other.code.contains(".value") && other.code.contains("SecretText")
                && other.path.hasPrefix("HCAppUI")
            {
                out.append("\(other.path): reads a SecretText. Fix: the UI only builds one (F154 G-S2)")
            }
        }
        return out
    }

    // --- G-S3: what the app stores --------------------------------------------------------------------------

    static func gs3(_ files: [File]) -> [String] {
        guard let file = files.first(where: { $0.path == "HCMenuBar/NSTaskWorkspace.swift" }) else {
            return ["NSTaskWorkspace.swift missing"]
        }
        // L-a: the allowlist expression must be exactly this one, the whole body of `allowed`, and the only
        // `allowed` (so `… || key == X` or a second store can't slip in beside it). Onboarding adds its progress
        // key (step, skips, asked permissions; never a secret).
        let allowed =
            "{ key == Hotkey.defaultsKey || key == SetupStore.key || key == OnboardingProgress.defaultsKey }"
        let declarations = file.code.components(separatedBy: "func allowed(")
        var exact = false
        if declarations.count == 2, let close = declarations[1].firstIndex(of: "}") {
            let body = declarations[1][...close].split(whereSeparator: \.isWhitespace).joined(separator: " ")
            exact = body == "_ key: String) -> Bool " + allowed
        }
        let fenced = file.code.components(separatedBy: "key ==").count - 1 == 3
        return exact && fenced ? [] : ["AppSettings: allowlist changed. Fix: exactly \(allowed) (G-S3)"]
    }

    // --- G-S5 / G-S6 / G-S7 ---------------------------------------------------------------------------------

    static func gs5(_ files: [File]) -> [String] {
        files.filter {
            $0.code.contains("RoutingLocation(base:") && $0.path != "HCMenuBar/ModelSetupWiring.swift"
                && $0.path != "HCAppCore/SetupFiles.swift"
        }.map { "\($0.path): builds the routing base. Fix: only ModelSetupWiring does (F154 G-S5)" }
    }

    static func gs6(_ files: [File]) -> [String] {
        let banned = ["Mode." + "live", ".li" + "ve", "liveCap" + "able", "ar" + "m(", "con" + "sent"]
        return files.filter { setupFiles.contains($0.path) }.flatMap { file in
            banned.filter { file.code.contains($0) }.map {
                "\(file.path): \($0). Fix: model setup can't touch the mode (F154 S8)"
            }
        }
    }

    static func gs7(_ files: [File]) -> [String] {
        files.filter { $0.path == "HCAppCore/RoutedProviders.swift" }.flatMap { file in
            ["SetupStore", ".save(", ".set("].filter { file.code.contains($0) }.map {
                "\(file.path): \($0). Fix: the derived provider is never persisted (F154 D2 c)"
            }
        }
    }

    @Test func theSetupSourcesPassEveryScan() throws {
        let files = try AppSources.files(in: Self.targets)
        for path in Self.setupFiles { #expect(files.contains { $0.path == path }, "\(path) missing") }
        var problems = Self.gs1(files) + Self.gs2(files) + Self.gs3(files) + Self.gs5(files)
        problems += Self.gs6(files.filter { $0.path != "HCAppCore/ModelSetupModel.swift" }) + Self.gs7(files)
        #expect(problems.isEmpty, "\(problems)")
        let model = try #require(files.first { $0.path == "HCAppCore/ModelSetupModel.swift" })
        #expect(!model.code.contains("liveCap" + "able") && !model.code.contains("ar" + "m("))
    }

    @Test func testsNeverNameTheRealApplicationSupportOrDefaults() throws {  // G-K5 extended
        for file in try KeyGuardrailTests.testFiles() where file.path.contains("HCAppCoreTests") {
            // Reading defaults to scan them for a key (RealLauncherKeyTests) is fine; building the real folder
            // or writing the real defaults is not.
            let banned = [
                "applicationSupport" + "Directory", "Library/Application " + "Support",
                "UserDefaults" + ".standard.set",
            ]
            for banned in banned {
                #expect(!file.code.contains(banned), "\(file.path): \(banned)")
            }
        }
    }

    @Test func plantedViolationsAreCaught() {
        let writer = File(path: "HCAppCore/RoutingScan.swift", code: "open(p, " + Self.writeOpen + ")")
        #expect(!Self.gs1([writer]).isEmpty)
        let render = File(path: "HCAppCore/ModelChoice.swift", code: "let t = \"" + Self.renderTag + "\\n\"")
        #expect(!Self.gs1([render]).isEmpty)
        let reveal = File(
            path: "HCAppCore/SecretText.swift",
            code: "public var text: String { value }\npublic func reveal() -> String")
        #expect(!Self.gs2([reveal]).isEmpty)
        let settings = File(
            path: "HCMenuBar/NSTaskWorkspace.swift", code: "key == Hotkey.defaultsKey || true")
        #expect(!Self.gs3([settings]).isEmpty)
        let good = """
            private func allowed(_ key: String) -> Bool {
                key == Hotkey.defaultsKey || key == SetupStore.key || key == OnboardingProgress.defaultsKey
            }
            """
        #expect(Self.gs3([File(path: "HCMenuBar/NSTaskWorkspace.swift", code: good)]).isEmpty)
        let widened = good.replacingOccurrences(of: "defaultsKey\n}", with: "defaultsKey || key == \"x\"\n}")
        #expect(!Self.gs3([File(path: "HCMenuBar/NSTaskWorkspace.swift", code: widened)]).isEmpty)
        let elsewhere = good + "\nfunc read(_ key: String) -> Bool { key == \"other\" }"
        #expect(!Self.gs3([File(path: "HCMenuBar/NSTaskWorkspace.swift", code: elsewhere)]).isEmpty)
        let base = File(path: "HCAppCore/Other.swift", code: "RoutingLocation(base: \"/x\")")
        #expect(!Self.gs5([base]).isEmpty)
        let live = File(path: "HCAppCore/ModelChoice.swift", code: "if mode == Mode." + "live {}")
        #expect(!Self.gs6([live]).isEmpty)
        let persisted = File(path: "HCAppCore/RoutedProviders.swift", code: "store.save(choice)")
        #expect(!Self.gs7([persisted]).isEmpty)
    }
}
