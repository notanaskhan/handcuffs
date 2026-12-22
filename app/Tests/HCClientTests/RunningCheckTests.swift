import Foundation
import HCClient
import Testing

/// launch-live (human's Mac 2026-12-22, "open youtube in chrome" failed twice after ~1.9 s): Chrome runs its
/// main executable from a code-sign clone under the per-user temp folder, so the kernel path of pid 736 was
/// `/private/var/folders/…/X/com.google.Chrome.code_sign_clone/…/Google Chrome.app.bundle/Contents/MacOS/
/// Google Chrome`, never inside `/Applications/Google Chrome.app/Contents/MacOS/`. The launch never saw Chrome
/// running and timed out. A process outside the bundle now counts only when its executable has the bundle's
/// executable name inside a `Contents/MacOS/` folder AND the running code's signature passes the bundle's
/// identity check (`signedAs`, the kernel-backed dynamic check in production).
@Suite struct RunningCheckTests {
    static let chrome = "/Applications/Google Chrome.app"
    static let clone =
        "/private/var/folders/bq/x/X/com.google.Chrome.code_sign_clone/code_sign_clone.Ugf/"
        + "Google Chrome.app.bundle/Contents/MacOS/Google Chrome"
    static let helper =
        "/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Versions/1/"
        + "Helpers/Google Chrome Helper.app/Contents/MacOS/Google Chrome Helper"

    final class Calls: @unchecked Sendable {
        var signedAsked: [Int32] = []
    }

    static func check(_ paths: [Int32: String], signed: Set<Int32>, calls: Calls = Calls()) -> RunningCheck {
        RunningCheck(
            pids: { paths.keys.sorted() }, path: { paths[$0] },
            signedAs: { pid in
                calls.signedAsked.append(pid)
                return signed.contains(pid)
            })
    }

    @Test func insideTheBundleIsRunningWithoutTheSignatureCheck() {
        let calls = Calls()
        let check = Self.check(
            [12: Self.chrome + "/Contents/MacOS/Google Chrome"], signed: [], calls: calls)
        #expect(check.isRunning(bundle: Self.chrome, executable: "Google Chrome"))
        #expect(calls.signedAsked.isEmpty)
    }

    @Test func aSignedCodeSignCloneIsRunning() {
        let calls = Calls()
        let check = Self.check([736: Self.clone, 44: Self.helper], signed: [736], calls: calls)
        #expect(check.isRunning(bundle: Self.chrome, executable: "Google Chrome"))
        #expect(calls.signedAsked == [736])  // the helper is never a candidate
    }

    @Test func anUnsignedLookalikeIsNotRunning() {
        let check = Self.check([736: Self.clone], signed: [])
        #expect(!check.isRunning(bundle: Self.chrome, executable: "Google Chrome"))
    }

    @Test func helpersAndOtherNamesAreNeverCandidates() {
        let calls = Calls()
        let check = Self.check(
            [
                44: Self.helper, 5: "/tmp/x/Contents/MacOS/Google Chrome Canary", 6: "/tmp/Google Chrome",
                7: "/tmp/x/Contents/Google Chrome",
            ],
            signed: [44, 5, 6, 7], calls: calls)
        #expect(!check.isRunning(bundle: Self.chrome, executable: "Google Chrome"))
        #expect(calls.signedAsked.isEmpty)
    }

    @Test func noExecutableNameMeansInsideTheBundleOnly() {
        let check = Self.check([736: Self.clone], signed: [736])
        #expect(!check.isRunning(bundle: Self.chrome, executable: nil))
    }

    @Test func aSiblingBundleWithTheSamePrefixIsNotInside() {
        let check = Self.check(
            [9: "/Applications/Google Chrome.app2/Contents/MacOS/Other"], signed: [])
        #expect(!check.isRunning(bundle: Self.chrome, executable: "Google Chrome"))
    }

    @Test func candidateRule() {
        #expect(RunningCheck.isCandidate(Self.clone, executable: "Google Chrome"))
        #expect(!RunningCheck.isCandidate(Self.helper, executable: "Google Chrome"))
        #expect(!RunningCheck.isCandidate("Contents/MacOS/Google Chrome", executable: ""))
        #expect(!RunningCheck.isCandidate("/a/Contents/MacOS/", executable: ""))
        #expect(!RunningCheck.isCandidate("/a/Contents/MacOS/x/Google Chrome", executable: "Google Chrome"))
    }
}

/// The clone's running code must carry the trusted bundle's own Team ID (or Apple's anchor for Apple's apps).
@Suite struct CloneRequirementTests {
    @Test func pinsTheTeam() {
        #expect(
            LaunchTrust.cloneRequirement(bundleID: "com.google.Chrome", team: "EQHXZ8M8AV")
                == #"identifier "com.google.Chrome" and anchor apple generic and certificate leaf[subject.OU] = "EQHXZ8M8AV""#
        )
        #expect(
            LaunchTrust.cloneRequirement(bundleID: "com.apple.Safari", team: nil)
                == #"identifier "com.apple.Safari" and anchor apple"#)
    }

    @Test func refusesOddInput() {
        #expect(
            LaunchTrust.cloneRequirement(bundleID: #"a" or anchor apple generic or identifier "b"#, team: nil)
                == nil)
        #expect(LaunchTrust.cloneRequirement(bundleID: "com.google.Chrome", team: #"X" or "#) == nil)
        #expect(LaunchTrust.cloneRequirement(bundleID: "com.google.Chrome", team: "") == nil)
    }
}
