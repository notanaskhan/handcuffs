import HCAppCore
import SwiftUI

/// What the column's buttons do (the wiring gives the closures; Stop is the menu's own Stop route).
public struct StepPanelActions {
    public var stop: () -> Void
    public var undo: () -> Void
    public var retry: () -> Void

    public init(stop: @escaping () -> Void, undo: @escaping () -> Void = {}, retry: @escaping () -> Void = {})
    {
        self.stop = stop
        self.undo = undo
        self.retry = retry
    }
}

/// Graphite's floating column (docs/design.md "Surfaces"): the live caption, then the step panel with the done,
/// stopped or error row. Plain `Text` only (no markdown: every string is passed verbatim), 320 pt wide.
public struct StepPanelView: View {
    let board: StepBoard
    let keys: [String]
    let actions: StepPanelActions
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    public init(board: StepBoard, keys: [String] = ["⌃", "⌥", "V"], actions: StepPanelActions) {
        self.board = board
        self.keys = keys
        self.actions = actions
    }

    public var body: some View {
        VStack(alignment: .trailing, spacing: 8) {
            if let caption = board.caption {
                CaptionCard(caption: caption, keys: keys)
                    .transition(.opacity.animation(.easeOut(duration: Graphite.captionIn)))
            }
            if let task = board.task {
                taskCard(task)
            }
        }
        .frame(width: Graphite.panelWidth, alignment: .trailing)
        .padding(12)  // room for the shadow inside the borderless window
    }

    private func taskCard(_ task: String) -> some View {
        VStack(alignment: .leading, spacing: Graphite.rowGap) {
            HStack(spacing: 8) {
                TileView(state: board.tile, size: 18)
                Text(verbatim: board.agent).font(.system(size: 13, weight: .semibold)).foregroundStyle(
                    Color.gText)
                Spacer(minLength: 8)
                if board.ending == nil {
                    HStack(spacing: 3) {
                        Keycap(text: "esc")
                        Keycap(text: "esc")
                    }
                    .accessibilityLabel("Press Escape twice to stop")
                    Button(action: actions.stop) { Text(verbatim: AppText.stop) }
                        .buttonStyle(GraphiteButtonStyle())
                }
            }
            Text(verbatim: task)
                .font(.system(size: 14, weight: .medium)).foregroundStyle(Color.gText)
                .lineLimit(1).truncationMode(.tail).padding(.top, 2)
            ForEach(Array(board.trail.enumerated()), id: \.offset) { _, step in
                StepRow(step: step, reduceMotion: reduceMotion)
                    .transition(
                        .asymmetric(
                            insertion: .offset(y: 6).combined(with: .opacity).animation(
                                .easeOut(duration: 0.14)),
                            removal: .opacity))
            }
            if board.steps.isEmpty && board.ending == nil {
                StepRow(step: .init(text: StepText.thinking, status: .current), reduceMotion: reduceMotion)
            }
            if let ending = board.ending {
                EndingRow(ending: ending, remaining: board.remaining, actions: actions)
                    .padding(.top, board.steps.isEmpty ? 0 : 4)
            }
        }
        .frame(width: Graphite.panelWidth - 2 * Graphite.panelPadding, alignment: .leading)
        .graphiteCard()
    }
}

struct StepRow: View {
    let step: StepFeed.Step
    let reduceMotion: Bool

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            icon.frame(width: 14, height: 14).alignmentGuide(.firstTextBaseline) { $0[.bottom] - 2 }
            Text(verbatim: step.text)
                .font(.system(size: 13, weight: step.status == .current ? .medium : .regular))
                .foregroundStyle(step.status == .current ? Color.gText : Color.gText2)
                .lineLimit(1).truncationMode(.tail)
        }
    }

    @ViewBuilder private var icon: some View {
        switch step.status {
        case .done:
            Image(systemName: "checkmark").font(.system(size: 11, weight: .semibold)).foregroundStyle(
                Color.gText3)
        case .current: Spinner(reduceMotion: reduceMotion)
        case .planned: Circle().fill(Color.gText3).frame(width: 5, height: 5)
        case .notAllowed:
            Image(systemName: "nosign").font(.system(size: 11, weight: .medium)).foregroundStyle(Color.gText2)
        case .unfinished: Capsule().fill(Color.gText3).frame(width: 8, height: 2)
        case .failed:
            Image(systemName: "xmark").font(.system(size: 11, weight: .semibold)).foregroundStyle(
                Color.gText2)
        }
    }
}

/// The accent 70 % arc that turns once a second (a still arc under Reduce Motion).
struct Spinner: View {
    let reduceMotion: Bool

    var body: some View {
        if reduceMotion {
            arc(0)
        } else {
            TimelineView(.animation) { context in
                arc(context.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 1) * 360)
            }
        }
    }

    private func arc(_ degrees: Double) -> some View {
        Circle().trim(from: 0, to: 0.7)
            .stroke(Color.gAccent, style: StrokeStyle(lineWidth: 1.8, lineCap: .round))
            .frame(width: 11, height: 11)
            .rotationEffect(.degrees(degrees))
    }
}

struct EndingRow: View {
    let ending: StepFeed.Ending
    let remaining: Double?
    let actions: StepPanelActions

    var body: some View {
        switch ending {
        case .done(let summary, let undo):
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) {
                    TileView(state: .done, size: 18, ink: .gSuccess)
                    doneText(summary)
                    Spacer(minLength: 6)
                    if undo {
                        Button(action: actions.undo) { Text(verbatim: StepText.undo) }
                            .buttonStyle(GraphiteButtonStyle(tinted: true))
                    }
                }
                GeometryReader { geo in
                    Capsule().fill(Color.gAccent.opacity(0.8))
                        .frame(width: geo.size.width * (remaining ?? 0), height: 2)
                }
                .frame(height: 2)
            }
        case .note(let line):
            Text(verbatim: line).font(.system(size: 13)).foregroundStyle(Color.gText2).lineLimit(3)
        case .stopped:
            HStack(spacing: 8) {
                TileView(state: .stopped, size: 18, ink: .gText2)
                Text(verbatim: StepText.stoppedLine).font(.system(size: 13)).foregroundStyle(Color.gText)
            }
        case .failed(let error):
            HStack(alignment: .top, spacing: 10) {
                TileView(state: .stopped, size: 20, ink: .gText2)
                VStack(alignment: .leading, spacing: 4) {
                    Text(verbatim: error.sentence).font(.system(size: 14, weight: .medium))
                        .foregroundStyle(Color.gText).fixedSize(horizontal: false, vertical: true)
                    if !error.detail.isEmpty {
                        Text(verbatim: error.detail).font(.system(size: 13)).foregroundStyle(Color.gText2)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if error.retry {
                        Button(action: actions.retry) { Text(verbatim: StepText.tryAgain) }
                            .buttonStyle(GraphiteButtonStyle()).padding(.top, 4)
                    }
                }
            }
        }
    }

    private func doneText(_ summary: String) -> some View {
        let parts = summary.split(separator: ":", maxSplits: 1)
        return HStack(alignment: .firstTextBaseline, spacing: 4) {
            Text(verbatim: parts.count == 2 ? "\(parts[0]):" : summary).foregroundStyle(Color.gText2)
            if parts.count == 2 {
                Text(verbatim: parts[1].trimmingCharacters(in: .whitespaces)).foregroundStyle(Color.gText)
                    .fontWeight(.medium)
            }
        }
        // 1.13: answers wrap
        .font(.system(size: 14)).lineLimit(4).fixedSize(horizontal: false, vertical: true)
    }
}

/// The caption (44 pt at rest, growing to four lines of transcript): an accent level meter, the transcript (its
/// newest words, the head trimmed; its last word dimmed: not yet settled), the fixed prompt line (send / cancel
/// keys, then the cap's countdown) and the voice keycaps.
struct CaptionCard: View {
    let caption: Caption
    let keys: [String]

    var body: some View {
        HStack(spacing: 10) {
            HStack(spacing: 2) {
                ForEach([0.45, 0.8, 1.0, 0.6, 0.85, 0.5], id: \.self) { h in
                    Capsule().fill(Color.gAccent).frame(width: 2.5, height: 16 * h)
                }
            }
            VStack(alignment: .leading, spacing: 2) {
                transcript.lineLimit(4).truncationMode(.head).fixedSize(horizontal: false, vertical: true)
                if let prompt = caption.prompt {
                    Text(verbatim: prompt).font(.system(size: 11)).foregroundStyle(Color.gText2).lineLimit(2)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            HStack(spacing: 3) { ForEach(keys, id: \.self) { Keycap(text: $0) } }
        }
        .frame(minHeight: 44 - 2 * 8)
        .frame(width: Graphite.panelWidth - 2 * Graphite.panelPadding)
        .graphiteCard(padding: 8)
        .accessibilityElement(children: .combine)
    }

    private var transcript: Text {
        guard caption.hasWords, let cut = caption.text.lastIndex(of: " ") else {
            return Text(verbatim: caption.text).font(.system(size: 14))
                .foregroundStyle(caption.hasWords ? Color.gText : Color.gText2)
        }
        let settled = String(caption.text[..<cut])
        let last = String(caption.text[cut...])
        return Text(
            "\(Text(verbatim: settled).foregroundStyle(Color.gText))\(Text(verbatim: last).foregroundStyle(Color.gText3))"
        )
        .font(.system(size: 14))
    }
}
