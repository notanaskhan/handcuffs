import AppKit
import SwiftUI
import Testing

@testable import HCAppCore
@testable import HCAppUI

/// Graphite: the column renders off-screen for every board (no window is shown). With `HC_RENDER_DIR` set, the
/// boards are also written there as PNGs (light and dark) for the human to look at; otherwise nothing is written.
@MainActor
@Suite struct GraphiteRenderTests {
    static let steps: [StepFeed.Step] = [
        .init(text: "Opening Google Chrome", status: .done),
        .init(text: "Typing into “Search”", status: .done),
        .init(text: "Clicking “lofi hip hop radio”…", status: .current),
    ]

    static var boards: [(String, StepBoard)] {
        let task = "Play lo-fi music on YouTube"
        let error = HumanError(
            sentence: "I couldn't bring up Google Chrome’s window.", detail: "Try again in a moment.")
        return [
            (
                "steps",
                StepBoard(
                    agent: "Housefly", tile: .acting, caption: nil, task: task, steps: steps, ending: nil)
            ),
            (
                "caption",
                StepBoard(
                    agent: "Housefly", tile: .listening,
                    caption: Caption(
                        mic: .listening, heard: "play some lo-fi music on you", key: "⌃⌥V", since: 0, now: 1),
                    task: nil,
                    steps: [],
                    ending: nil)
            ),
            (
                "done",
                StepBoard(
                    agent: "Housefly", tile: .done, caption: nil, task: task,
                    steps: steps.map { .init(text: StepText.finished($0.text), status: .done) },
                    ending: .done(summary: "Done: play lo-fi music on YouTube", undo: true), remaining: 0.6)
            ),
            (
                "error",
                StepBoard(
                    agent: "Housefly", tile: .idle, caption: nil, task: task,
                    steps: [.init(text: "Looking for “Search”", status: .unfinished)], ending: .failed(error))
            ),
            (
                "stopped",
                StepBoard(
                    agent: "Housefly", tile: .stopped, caption: nil, task: task, steps: [steps[0]],
                    ending: .stopped)
            ),
        ]
    }

    @Test func everyBoardRendersAtTheColumnWidth() throws {
        for (name, board) in Self.boards {
            let image = try #require(
                Self.image(StepPanelView(board: board, actions: .init(stop: {})), dark: false))
            #expect(image.width >= Int(Graphite.panelWidth), "\(name)")
        }
        #expect(StepBoard(feed: nil, agent: nil, tile: .idle, caption: nil, now: 0).isEmpty)
    }

    @Test func theRendererOrdersThePanelOutWhenTheBoardIsEmpty() {
        let renderer = StepPanelRenderer(actions: .init(stop: {}))
        renderer.screen = { CGRect(x: 0, y: 0, width: 1440, height: 875) }
        renderer.render(StepBoard(feed: nil, agent: nil, tile: .idle, caption: nil, now: 0), keys: [])
        #expect(!renderer.panel.isVisible)
        #expect(!renderer.panel.canBecomeKey && !renderer.panel.canBecomeMain)
        #expect(renderer.panel.styleMask.contains(.nonactivatingPanel))
    }

    @Test func writeBoardsWhenAsked() throws {
        guard let dir = ProcessInfo.processInfo.environment["HC_RENDER_DIR"] else { return }
        for dark in [false, true] {
            let board = VStack(alignment: .leading, spacing: 18) {
                Text(verbatim: "Graphite, as built (\(dark ? "dark" : "light"))").font(
                    .system(size: 22, weight: .bold)
                )
                .foregroundStyle(Color.gText)
                HStack(spacing: 22) {
                    ForEach(TileState.allCases, id: \.self) { state in
                        VStack(spacing: 6) {
                            TileView(state: state, size: 44, cut: .gRaised)
                            Text(verbatim: state.spoken).font(.system(size: 12)).foregroundStyle(Color.gText2)
                        }
                    }
                }
                HStack(alignment: .top, spacing: 18) {
                    VStack(alignment: .trailing, spacing: 0) {
                        ForEach(Self.boards.prefix(3), id: \.0) { item in
                            StepPanelView(board: item.1, actions: .init(stop: {}))
                        }
                    }
                    VStack(alignment: .trailing, spacing: 0) {
                        ForEach(Self.boards.suffix(2), id: \.0) { item in
                            StepPanelView(board: item.1, actions: .init(stop: {}))
                        }
                    }
                }
            }
            .padding(28)
            .background(Color.gRaised)
            let image = try #require(Self.image(board, dark: dark))
            try Self.write(image, to: "\(dir)/graphite-surfaces-\(dark ? "dark" : "light").png")
        }
    }

    /// The confirmation card as built (AppKit, layer-backed), drawn off-screen into a PNG.
    @Test func writeTheCardWhenAsked() throws {
        guard let dir = ProcessInfo.processInfo.environment["HC_RENDER_DIR"] else { return }
        for dark in [false, true] {
            let renderer = ConfirmRenderer()
            let appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
            renderer.panel.appearance = appearance
            renderer.content.appearance = appearance
            let card = try ConfirmRenderingTests.card(
                target: "Send", text: "To Sam: Notes from today attached.")
            renderer.layout(card)
            let view = renderer.content
            let rep = try #require(view.bitmapImageRepForCachingDisplay(in: view.bounds))
            rep.size = view.bounds.size
            appearance?.performAsCurrentDrawingAppearance { view.cacheDisplay(in: view.bounds, to: rep) }
            let image = try #require(rep.cgImage)
            try Self.write(image, to: "\(dir)/graphite-card-\(dark ? "dark" : "light").png")
        }
    }

    static func image(_ view: some View, dark: Bool) -> CGImage? {
        var made: CGImage?
        NSAppearance(named: dark ? .darkAqua : .aqua)?.performAsCurrentDrawingAppearance {
            let renderer = ImageRenderer(content: view.environment(\.colorScheme, dark ? .dark : .light))
            renderer.scale = 2
            made = renderer.cgImage
        }
        return made
    }

    static func write(_ image: CGImage, to path: String) throws {
        let rep = NSBitmapImageRep(cgImage: image)
        let data = try #require(rep.representation(using: .png, properties: [:]))
        try data.write(to: URL(fileURLWithPath: path))
    }
}
