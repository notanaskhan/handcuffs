import AppKit

// F065 manual check target (contract Rev 2): `ElectronLike.app`, bundle id dev.hcfixture.ElectronLike,
// built by app/Support/make-electron-like-app.sh. AppKit only (no SwiftUI macros on CLT 27.3).
// Usage: ElectronLikeFixture [--inert]

let arguments = CommandLine.arguments.dropFirst().filter { !$0.hasPrefix("-psn_") }
guard arguments.allSatisfy({ $0 == "--inert" }) else {
    FileHandle.standardError.write(Data("usage: ElectronLikeFixture [--inert]\n".utf8))
    exit(2)
}

MainActor.assumeIsolated {
    let app = ElectronLikeApplication.shared as! ElectronLikeApplication
    app.inert = arguments.contains("--inert")
    app.setActivationPolicy(.regular)

    let content = GatedView(frame: NSRect(x: 0, y: 0, width: 640, height: 520))
    for index in 0..<40 {
        let button = NSButton(title: "Item \(index + 1)", target: nil, action: nil)
        button.frame = NSRect(x: 20 + (index % 4) * 150, y: 470 - (index / 4) * 34, width: 140, height: 28)
        content.addSubview(button)
    }
    for index in 0..<4 {
        let field = NSTextField(string: "")
        field.placeholderString = "Field \(index + 1)"
        field.setAccessibilityLabel("Field \(index + 1)")
        field.frame = NSRect(x: 20 + index * 150, y: 100, width: 140, height: 24)
        content.addSubview(field)
    }
    app.onReveal = { on in
        content.revealed = on
    }

    let window = NSWindow(
        contentRect: content.frame, styleMask: [.titled, .closable], backing: .buffered, defer: false)
    window.title = "handcuffs electron-like fixture"
    window.contentView = content
    window.center()
    window.makeKeyAndOrderFront(nil)
    app.run()
}
