import Foundation

/// F159: the brain spawns the hc-client signed inside this app (`Contents/MacOS/hc-client`), so privacy grants
/// stay with the app's stable signature instead of a loose build product. The app names it in the brain's
/// environment as `HC_CLIENT_PATH` (the brain's existing absolute-only override); the value is computed from the
/// app's own bundle, never copied from the app's environment. Outside an .app bundle (tests, `swift run`) it is
/// absent and the brain falls back to its own candidates.
extension BrainEnvironment {
    static let clientKey = "HC_CLIENT_PATH"
    static let ownClient: String? = bundledClient(bundlePath: Bundle.main.bundlePath)

    static func bundledClient(bundlePath: String, fileManager: FileManager = .default) -> String? {
        guard bundlePath.hasPrefix("/"), bundlePath.hasSuffix(".app") else { return nil }
        let client = bundlePath + "/Contents/MacOS/hc-client"
        return fileManager.isExecutableFile(atPath: client) ? client : nil
    }
}
