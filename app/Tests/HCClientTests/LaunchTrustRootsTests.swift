import HCClient
import Testing

/// F191 step 2 (D6, D16, Rev 1 R1): LaunchTrust's location rule is the catalog's: the four roots (the current
/// user's ~/Applications included), at most one nested folder, clean paths, no symlink except Apple's Safari
/// cryptex link. Pure; the signature rule is checked by ActGuardrailTests.
@Suite struct LaunchTrustRootsTests {
    static let home = "/Users/me"
    static let cryptex = AppLocation.cryptexRoot

    @Test func acceptsFourRootsAndOneNestedLevel() {
        for path in [
            "/Applications/X.app", "/Applications/Utilities/X.app", "/System/Applications/X.app",
            "/System/Library/CoreServices/X.app", "/Users/me/Applications/X.app",
            "/Users/me/Applications/Chrome Apps.localized/YouTube.app",
        ] {
            #expect(LaunchTrust.allowedLocation(path, home: Self.home), "\(path)")
            #expect(
                LaunchTrust.trustedPath(unresolved: path, resolved: path, home: Self.home, linkOwner: nil)
                    == path)
        }
        #expect(LaunchTrust.roots(home: Self.home).count == 4)
    }

    @Test func refusesOtherUserTraversalDepthAndNesting() {
        for path in [
            "/Users/other/Applications/X.app", "/Applications/../tmp/X.app", "/Applications/./X.app",
            "/Applications//X.app", "/Applications/A/B/X.app", "/Applications/Y.app/X.app",
            "/Users/me/Downloads/X.app", "/applications/X.app", "/Applications/X", "/Applications/.app",
            "/Applications/.Hidden/X.app", "/Applications/A/..", "/Applications/X.app/",
            "/Applications/Xcode.app/Contents/Applications/Instruments.app", Self.cryptex + "Safari.app",
        ] {
            #expect(!LaunchTrust.allowedLocation(path, home: Self.home), "\(path)")
            #expect(
                LaunchTrust.trustedPath(unresolved: path, resolved: path, home: Self.home, linkOwner: nil)
                    == nil)
        }
        for path in ["/Users/me/Applications/X.app", "/Users/other/Applications/X.app"] {
            #expect(!LaunchTrust.allowedLocation(path, home: nil), "\(path) with no home")
        }
    }

    @Test func refusesSymlinkedBundle() {
        #expect(
            LaunchTrust.trustedPath(
                unresolved: "/Applications/Xcode.app", resolved: "/Applications/Xcode-16.app",
                home: Self.home,
                linkOwner: 501) == nil)
        #expect(
            LaunchTrust.trustedPath(
                unresolved: "/Applications/X.app", resolved: "/Users/me/Downloads/X.app", home: Self.home,
                linkOwner: 0) == nil)
        #expect(
            LaunchTrust.trustedPath(
                unresolved: "/Users/me/Downloads/X.app", resolved: "/Users/me/Downloads/X.app",
                home: Self.home,
                linkOwner: nil) == nil)
    }

    @Test func cryptexLinkedSafari() {
        let resolved = Self.cryptex + "Safari.app"
        #expect(
            LaunchTrust.trustedPath(
                unresolved: "/Applications/Safari.app", resolved: resolved, home: Self.home, linkOwner: 0)
                == resolved)
        let refused: [(String, String, UInt32?)] = [
            ("/Applications/Safari.app", resolved, 501), ("/Applications/Safari.app", resolved, nil),
            ("/Applications/Safari.app", "/Users/me/Evil.app", 0),
            ("/Applications/Safari.app", "/Applications/Other.app", 0),
            ("/Applications/Safari.app", Self.cryptex + "Sub/Safari.app", 0),
            ("/Applications/Safari.app", Self.cryptex + "Other.app", 0),
            ("/System/Applications/Safari.app", resolved, 0),
            ("/System/Library/CoreServices/Safari.app", resolved, 0),
            ("/Users/me/Applications/Safari.app", resolved, 0),
            ("/Applications/Utilities/Safari.app", resolved, 0),
            (resolved, resolved, nil), (resolved, resolved, 0),
            ("/System/Cryptexes/App/System/Applications/Safari.app", resolved, 0),
            ("/Applications/../Applications/Safari.app", resolved, 0),
        ]
        for (unresolved, target, owner) in refused {
            #expect(
                LaunchTrust.trustedPath(
                    unresolved: unresolved, resolved: target, home: Self.home, linkOwner: owner)
                    == nil, "\(unresolved) → \(target) owner \(String(describing: owner))")
        }
    }
}
