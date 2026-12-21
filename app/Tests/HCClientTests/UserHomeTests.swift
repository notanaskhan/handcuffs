import HCClient
import Testing

/// F191 D5 (step 1): the current user's home comes from the password database (`getpwuid(getuid())`), never
/// `$HOME`; it must be absolute, clean and its own resolved path, or the fourth root is dropped (fail closed).
@Suite struct UserHomeTests {
    @Test func homeFromPasswdNotEnv() {
        #expect(UserHome.resolve(pwDir: "/Users/me", resolved: "/Users/me") == "/Users/me")
        #expect(UserHome.resolve(pwDir: "/var/home/me", resolved: "/var/home/me") == "/var/home/me")
        for (pwDir, resolved) in [
            ("Users/me", "Users/me"), ("/Users/../me", "/me"), ("/Users//me", "/Users/me"),
            ("/Users/./me", "/Users/me"), ("/Users/me/", "/Users/me"), ("", ""), ("/", "/"),
            ("/Users/me", "/Volumes/Other/me"),
        ] as [(String, String)] {
            #expect(UserHome.resolve(pwDir: pwDir, resolved: resolved) == nil, "\(pwDir) → \(resolved)")
        }
        #expect(UserHome.resolve(pwDir: nil, resolved: nil) == nil)
        #expect(UserHome.resolve(pwDir: "/Users/me", resolved: nil) == nil)
    }

    @Test func aHomeRootNeverShadowsAFixedOrCryptexRoot() {
        #expect(AppLocation.roots(home: "/Users/me").last == "/Users/me/Applications/")
        #expect(AppLocation.roots(home: nil).count == 3)
        #expect(AppLocation.roots(home: "/System").count == 3)  // /System/Applications/ is already a root
        #expect(AppLocation.roots(home: "/System/Volumes/Preboot/Cryptexes/App/System").count == 3)
    }
}
