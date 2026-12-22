import Foundation

/// Speech download (product mode, docs/launch.md § P; F117's "only after consent"; ADR 0065): when this Mac
/// supports on-device speech but Apple's model isn't installed, the menu offers a one-click download. The click
/// is the consent; nothing downloads otherwise. The model is shared system-wide, so the client's next press
/// re-probes and listens (no restart). All decisions are here; `HCMenuBar/SpeechAssets.swift` is the only file
/// that talks to Apple's asset inventory, and tests use a fake.

/// What the asset inventory says for this Mac's language: the chosen locale's identifier when one is supported.
public enum SpeechAssetStatus: Sendable, Equatable {
    case installed(locale: String)
    case notInstalled(locale: String)
    case downloading(locale: String)
    case unsupported
}

public enum SpeechInstallOutcome: Sendable, Equatable {
    case installed
    case failed
}

/// The seam over Apple's asset inventory. `status` only reads; `install` is called only after the user's click.
public protocol SpeechAssets: Sendable {
    func status() async -> SpeechAssetStatus
    /// Downloads and installs the model for the status's locale. `progress` gets 0...1 as it moves.
    func install(progress: @escaping @MainActor @Sendable (Double) -> Void) async -> SpeechInstallOutcome
}

@MainActor
public final class SpeechSetupModel {
    public enum State: Sendable, Equatable {
        case unknown
        case installed
        case offer(name: String)
        case downloading(name: String, percent: Int)
        case failed(name: String)
        /// Downloaded by this app in this run: the menu says so once.
        case ready
        case unsupported
    }

    let assets: any SpeechAssets
    let displayName: @Sendable (String) -> String
    public var onChange: () -> Void = {}
    public private(set) var state = State.unknown {
        didSet { if state != oldValue { onChange() } }
    }
    private var busy = false

    /// `displayName` turns a locale identifier into words ("en_IN" → "English (India)").
    public init(
        assets: any SpeechAssets,
        displayName: @escaping @Sendable (String) -> String = { SpeechSetupModel.name($0, in: .current) }
    ) {
        self.assets = assets
        self.displayName = displayName
    }

    public nonisolated static func name(_ identifier: String, in locale: Locale) -> String {
        locale.localizedString(forIdentifier: identifier) ?? identifier
    }

    /// Reads the status (never downloads). Ignored while a download runs, and after a failure until the next
    /// click, so the menu keeps the error line.
    public func refresh() async {
        guard !busy else { return }
        let status = await assets.status()
        guard !busy else { return }
        if case .failed = state, case .notInstalled = status { return }
        switch status {
        case .installed: if state != .ready { state = .installed }
        case .notInstalled(let id): state = .offer(name: displayName(id))
        case .downloading(let id):
            if case .downloading = state { return }
            state = .downloading(name: displayName(id), percent: 0)
        case .unsupported: state = .unsupported
        }
    }

    /// The menu item's click: the user's consent. Only from an offer or a failed attempt.
    public func download() async {
        let name: String
        switch state {
        case .offer(let offered), .failed(let offered): name = offered
        default: return
        }
        guard !busy else { return }
        busy = true
        state = .downloading(name: name, percent: 0)
        let outcome = await assets.install { [weak self] fraction in
            guard let self, self.busy else { return }
            self.state = .downloading(name: name, percent: Self.percent(fraction))
        }
        busy = false
        state = outcome == .installed ? .ready : .failed(name: name)
    }

    nonisolated static func percent(_ fraction: Double) -> Int {
        guard fraction.isFinite else { return 0 }
        return Int((min(max(fraction, 0), 1) * 100).rounded(.down))
    }

    /// The menu's rows for this state: an action row to click, or a status line.
    public var menuRows: [MenuModel.SpeechRow] {
        switch state {
        case .unknown, .installed, .unsupported: []
        case .offer(let name): [.download(AppText.downloadSpeech(name))]
        case .downloading(_, let percent): [.line(AppText.downloadingSpeech(percent))]
        case .failed(let name):
            [.line(AppText.speechDownloadFailed), .download(AppText.downloadSpeech(name))]
        case .ready: [.line(AppText.speechReady)]
        }
    }

    /// The push-to-talk line for a speech refusal, when the download explains it better than "isn't ready".
    public var pttHint: String? {
        switch state {
        case .offer(let name), .failed(let name): AppText.speechNeedsDownload(name)
        case .downloading(_, let percent): AppText.speechStillDownloading(percent)
        default: nil
        }
    }
}

extension AppText {
    public static let speechReady = "Speech ready"
    public static let speechDownloadFailed = "Couldn't download speech. Check your internet and try again."

    /// The consent row: what, for which language, and from where. Apple's API doesn't report a size.
    public static func downloadSpeech(_ name: String) -> String {
        "Download speech for \(sanitise(name, max: 60)) from Apple"
    }

    public static func downloadingSpeech(_ percent: Int) -> String { "Downloading speech… \(percent)%" }

    public static func speechNeedsDownload(_ name: String) -> String {
        "Speech isn't downloaded yet. In the handcuffs menu, choose \u{201C}\(downloadSpeech(name))\u{201D}."
    }

    public static func speechStillDownloading(_ percent: Int) -> String {
        "Speech is still downloading (\(percent)%). Hold the key again when it's done."
    }
}
