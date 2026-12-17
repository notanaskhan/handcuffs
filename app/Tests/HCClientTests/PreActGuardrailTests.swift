import Foundation
import Testing

/// F179 static checks (docs/sprints/F179.md § 7, R8, R9, S2): no Screen Recording paths, one stage-evidence
/// rule, an explicit language preference list, a stateless pre-act check off the stop-tap thread.
@Suite struct PreActGuardrailTests {
    typealias Files = [(path: String, code: String)]

    static func tree() throws -> Files { try LifecycleGuardrailTests.tree() }

    /// G9: in HCReach only StageEvidence.swift filters windows on layer 0 together with on-screen.
    static func stageFilters(_ files: Files) -> [String] {
        files.filter {
            $0.path.hasPrefix("HCReach/") && $0.code.contains(try! Regex(#"layer\s*==\s*0"#))
                && $0.code.contains("onScreen") && $0.path != "HCReach/StageEvidence.swift"
        }.map(\.path)
    }

    /// G6: the reach and act paths (HCReach, HCClient) read no window titles or owner names from the window
    /// server and never import ScreenCaptureKit: v1.0 asks for no Screen Recording (F074's capture module,
    /// HCCapture, is the one place that may, behind its own grant).
    static func screenRecordingUses(_ files: Files) -> [String] {
        files.filter { file in
            guard file.path.hasPrefix("HCReach/") || file.path.hasPrefix("HCClient/") else { return false }
            return file.code.contains("kCGWindowName") || file.code.contains("kCGWindowOwnerName")
                || file.code.contains(try! Regex(#"import\s+ScreenCaptureKit"#))
        }.map(\.path)
    }

    @Test func noScreenRecordingPaths() throws {
        #expect(Self.screenRecordingUses(try Self.tree()) == [])
        #expect(Self.screenRecordingUses([("HCReach/X.swift", "let t = e[kCGWindowName as String]")]) != [])
        #expect(Self.screenRecordingUses([("HCClient/X.swift", "import ScreenCaptureKit")]) != [])
    }

    @Test func oneStageEvidenceRule() throws {
        #expect(Self.stageFilters(try Self.tree()) == [])
        let planted = "let v = all.filter { $0.layer == 0 && $0.onScreen }"
        #expect(Self.stageFilters([("HCReach/ReachCheck.swift", planted)]) == ["HCReach/ReachCheck.swift"])
    }

    /// G7: the preference list is always passed, and only AppLanguage resolves languages.
    @Test func explicitPreferenceListOnly() throws {
        let files = try Self.tree()
        #expect(
            LifecycleGuardrailTests.hits(#"preferredLocalizations\s*\("#, in: files) == [
                "HCClient/AppLanguage.swift"
            ])
        #expect(LifecycleGuardrailTests.hits(#"forPreferences:\s*nil"#, in: files) == [])
        let language = try #require(files.first { $0.path == "HCClient/AppLanguage.swift" }).code
        #expect(!language.contains("Locale.preferredLanguages") && !language.contains("Bundle.main"))
        #expect(
            LifecycleGuardrailTests.hits("Library/Containers", in: files) == ["HCClient/AppLanguage.swift"])
    }

    /// G8: the pre-act check keeps nothing between acts, and the act handler asks it once per act.
    @Test func statelessPreActCheckAskedOncePerAct() throws {
        let files = try Self.tree()
        let preAct = try #require(files.first { $0.path == "HCClient/PreActReach.swift" }).code
        #expect(preAct.contains("public enum PreActReach"))
        #expect(!preAct.contains(try! Regex(#"static\s+(var|let)"#)) && !preAct.contains("class "))
        let live = try #require(files.first { $0.path == "HCClient/LiveHandler.swift" }).code
        #expect(live.components(separatedBy: "!reachable(body)").count == 2)
        let app = try #require(files.first { $0.path == "HCClient/ClientApp.swift" }).code
        #expect(app.contains("service.queue.sync { service.preAct(body.app) == .reachable }"))
    }

    /// R9: the stop tap never runs a reach check (it must stay fast and lock-free).
    @Test func theStopTapNeverChecksReach() throws {
        let tap = try Self.tree().filter { $0.path.contains("StopTap") }
        #expect(!tap.isEmpty)
        for file in tap {
            #expect(!file.code.contains("PreActReach") && !file.code.contains("Reach.check"), "\(file.path)")
            #expect(!file.code.contains("preAct("), "\(file.path)")
        }
    }
}
