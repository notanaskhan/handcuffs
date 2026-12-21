import AppKit
import FixtureKit
import SwiftUI

/// Entry point: parses launch flags, handles `--print-elements` without a window, then starts SwiftUI.
@main
enum FixtureMain {
    @MainActor static func main() {
        let options: FixtureOptions
        do {
            options = try FixtureOptions.parse(CommandLine.arguments)
        } catch {
            FileHandle.standardError.write(Data("FixtureApp: \(error)\n".utf8))
            exit(2)
        }
        if options.printElements {
            guard let json = try? FixtureCatalog.elementsJSON() else { exit(1) }
            FileHandle.standardOutput.write(json + Data("\n".utf8))
            exit(0)
        }
        LaunchOptions.current = options
        FixtureSwiftUIApp.main()
    }
}

/// The parsed flags, handed to the SwiftUI app (which is created without arguments).
@MainActor enum LaunchOptions {
    static var current = FixtureOptions()
}

struct FixtureSwiftUIApp: App {
    @NSApplicationDelegateAdaptor(FixtureAppDelegate.self) private var delegate
    // Plain stored model, not `@State`: in SDK 27.3 `@State` is a macro whose SwiftUIMacros plugin ships only
    // with Xcode, not the Command Line Tools. SwiftUI creates the App once, and `@Observable` drives updates.
    private let model = FixtureModel(options: LaunchOptions.current)

    var body: some Scene {
        Window("handcuffs fixture", id: "fixture") {
            FixtureView(model: model)
        }
        .windowResizability(.contentSize)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button(FixtureCatalog.addRow.label) { model.addRow() }
                    .keyboardShortcut("n")
                    .accessibilityIdentifier(FixtureCatalog.addRow.id)
                    .accessibilityLabel(FixtureCatalog.addRow.label)
            }
        }
    }
}

/// A regular, activating app even when started as a bare executable.
final class FixtureAppDelegate: NSObject, NSApplicationDelegate {
    private var payWindow: PayWindow?
    private var buyWindow: BuyWindow?
    private var searchWindow: SearchWindow?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        NSApp.activate()
        if LaunchOptions.current.payWindow, !LaunchOptions.current.opaque {
            payWindow = PayWindow()  // F186 Rev 3: only with --pay-window
        }
        if LaunchOptions.current.buyWindow, !LaunchOptions.current.opaque {
            buyWindow = BuyWindow()  // F186 Rev 4: only with --buy-window
        }
        if LaunchOptions.current.searchWindow, !LaunchOptions.current.opaque {
            searchWindow = SearchWindow()  // F186 Rev 4: only with --search-window
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}
