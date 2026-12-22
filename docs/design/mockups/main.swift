// Renders docs/design/<direction>-<light|dark>.png. Run: docs/design/mockups/render.sh
import SwiftUI
import AppKit

struct Board: View {
    let t: Theme
    let tagline: String
    var body: some View {
        VStack(alignment: .leading, spacing: 30) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                Text(t.name).font(t.voice(30, .bold)).foregroundStyle(t.text)
                Text(t.dark ? "Dark" : "Light").font(t.ui(15, .medium)).foregroundStyle(t.text3)
                Spacer()
                Text(tagline).font(t.ui(13)).foregroundStyle(t.text2)
            }
            section("Character + menu bar") { MenuBarStrip(t: t) }
            HStack(alignment: .top, spacing: 40) {
                section("Cursor glides, then marks the target") { CursorScene(t: t) }
                VStack(alignment: .leading, spacing: 26) {
                    section("Step panel (under the menu bar)") { StepPanel(t: t) }
                    section("Live caption (holding \u{2303}\u{2325}V)") { CaptionView(t: t) }
                }
            }
            HStack(alignment: .top, spacing: 40) {
                VStack(alignment: .leading, spacing: 26) {
                    section("Confirmation card") { ConfirmCard(t: t) }
                    section("Done + Undo") { DoneRow(t: t) }
                    section("Error, in a sentence") { ErrorRow(t: t) }
                }
                section("Onboarding: permissions") { OnboardingScreen(t: t) }
            }
        }
        .padding(40)
        .frame(width: 1080)
        .background(t.backdrop)
        .environment(\.colorScheme, t.dark ? .dark : .light)
    }
    func section<C: View>(_ title: String, @ViewBuilder _ c: () -> C) -> some View {
        VStack(alignment: .leading, spacing: 12) { Label2(t: t, s: title); c() }
    }
}

@MainActor func render() {
    let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "."
    let tags: [Direction: String] = [.graphite: "Quiet system surfaces, one signal colour", .ink: "Warm paper, ink, and a pointer with a face"]
    for d in Direction.allCases {
        for dark in [false, true] {
            let t = Theme.make(d, dark: dark)
            let r = ImageRenderer(content: Board(t: t, tagline: tags[d]!))
            r.scale = 1.5
            guard let cg = r.cgImage else { print("render failed \(d)"); continue }
            let rep = NSBitmapImageRep(cgImage: cg)
            let data = rep.representation(using: .png, properties: [:])!
            let path = "\(out)/\(d.rawValue)-\(dark ? "dark" : "light").png"
            try! data.write(to: URL(fileURLWithPath: path))
            print("wrote \(path) \(data.count / 1024) KB")
        }
    }
}
MainActor.assumeIsolated { render() }
