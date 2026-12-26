import HCAppCore
import SwiftUI

/// What the onboarding window's buttons do (the wiring forwards each to `OnboardingModel`).
public struct OnboardingActions {
    public var next: () -> Void = {}
    public var back: () -> Void = {}
    public var skip: () -> Void = {}
    public var permission: (Permission) -> Void = { _ in }
    public var help: (Permission) -> Void = { _ in }
    public var action: () -> Void = {}
    public var stop: () -> Void = {}

    public init() {}
}

/// Graphite onboarding (docs/design.md direction A, "Onboarding"): a 600 pt window, the Tile at 40 pt, a 22 pt
/// bold title, plain body text, the step's content, then Back · Skip (with its consequence) · Continue.
/// Plain `Text(verbatim:)` only; every string comes from `OnboardingBoard`.
public struct OnboardingView: View {
    public static let size = CGSize(width: 600, height: 520)
    let board: OnboardingBoard
    let actions: OnboardingActions

    public init(board: OnboardingBoard, actions: OnboardingActions) {
        self.board = board
        self.actions = actions
    }

    public var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top) {
                TileView(state: board.tile, size: 40)
                Spacer()
                Text(verbatim: board.stepLine).font(.system(size: 12)).foregroundStyle(Color.gText3)
            }
            Text(verbatim: board.title)
                .font(.system(size: 22, weight: .bold)).foregroundStyle(Color.gText)
                .padding(.top, 16)
            Text(verbatim: board.body)
                .font(.system(size: 13)).foregroundStyle(Color.gText2)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 6)
            content.padding(.top, 18)
            Spacer(minLength: 12)
            footer
        }
        .padding(.horizontal, 28)
        .padding(.top, 24)
        .padding(.bottom, 20)
        .frame(width: Self.size.width, alignment: .leading)
        .frame(minHeight: Self.size.height, alignment: .top)
        .background(Color.gSurface)
    }

    @ViewBuilder private var content: some View {
        switch board.step {
        case .intro:
            HStack {
                Spacer()
                StepPanelView(board: Self.sample, keys: board.keys, actions: .init(stop: {}))
                    .allowsHitTesting(false)
                Spacer()
            }
        case .permissions:
            VStack(alignment: .leading, spacing: 10) {
                if let banner = board.banner { Banner(text: banner) }
                PermissionList(rows: board.rows, actions: actions)
            }
        case .done:
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 4) { ForEach(board.keys, id: \.self) { Keycap(text: $0) } }
                if !board.left.isEmpty {
                    Text(verbatim: AppText.onboardingLeftHeader)
                        .font(.system(size: 12)).foregroundStyle(Color.gText2).padding(.top, 6)
                    ForEach(board.left, id: \.self) { line in
                        Label {
                            Text(verbatim: line).font(.system(size: 13)).foregroundStyle(Color.gText)
                        } icon: {
                            Image(systemName: "circle").font(.system(size: 9)).foregroundStyle(Color.gText3)
                        }
                    }
                }
            }
        case .speech, .model, .practice:
            StatusBox(board: board, actions: actions)
        case .welcome:
            EmptyView()
        }
    }

    private var footer: some View {
        VStack(alignment: .trailing, spacing: 8) {
            if let consequence = board.consequence, !consequence.isEmpty {
                Text(verbatim: consequence)
                    .font(.system(size: 12)).foregroundStyle(Color.gText2)
                    .multilineTextAlignment(.trailing)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: 420, alignment: .trailing)
            }
            HStack(spacing: 8) {
                if board.backVisible {
                    Button(action: actions.back) { Text(verbatim: AppText.onboardingBack) }
                        .buttonStyle(GraphiteButtonStyle())
                }
                Spacer()
                if let skip = board.skip {
                    Button(action: actions.skip) { Text(verbatim: skip) }
                        .buttonStyle(GraphiteButtonStyle())
                }
                Button(action: actions.next) { Text(verbatim: board.primary) }
                    .buttonStyle(GraphiteButtonStyle(primary: true))
                    .disabled(!board.primaryEnabled)
                    .opacity(board.primaryEnabled ? 1 : 0.4)
            }
        }
    }

    /// The intro's one visual: the step panel as Housefly shows it while working.
    static var sample: StepBoard {
        StepBoard(
            agent: AgentName.current, tile: .acting, caption: nil, task: "Play lo-fi music on YouTube",
            steps: [
                .init(text: "Opening Google Chrome", status: .done),
                .init(text: "Searching YouTube", status: .done),
                .init(text: "Playing “lofi hip hop radio”…", status: .current),
            ], ending: nil)
    }
}

/// The raised group box Graphite uses for lists.
struct GraphiteGroup<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) { content }
            .background(
                RoundedRectangle(cornerRadius: Graphite.panelRadius - 2, style: .continuous).fill(
                    Color.gRaised)
            )
            .overlay(
                RoundedRectangle(cornerRadius: Graphite.panelRadius - 2, style: .continuous)
                    .strokeBorder(Color.gHairline, lineWidth: 1))
    }
}

/// A one-line warning above the list (a terminal launch). Grey, never the accent (the accent means "acting").
struct Banner: View {
    let text: String

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "exclamationmark.triangle").foregroundStyle(Color.gText2)
            Text(verbatim: text).font(.system(size: 12)).foregroundStyle(Color.gText)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: Graphite.controlRadius, style: .continuous).fill(Color.gRaised))
    }
}

/// Speech, model and practice: a status line and the step's one button (plus Stop while the practice runs).
struct StatusBox: View {
    let board: OnboardingBoard
    let actions: OnboardingActions

    var body: some View {
        GraphiteGroup {
            HStack(spacing: 12) {
                Image(systemName: symbol).font(.system(size: 16)).foregroundStyle(Color.gText2).frame(
                    width: 22)
                Text(verbatim: board.status ?? "")
                    .font(.system(size: 13)).foregroundStyle(Color.gText)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                if board.stopVisible {
                    HStack(spacing: 3) {
                        Keycap(text: "esc")
                        Keycap(text: "esc")
                    }
                    Button(action: actions.stop) { Text(verbatim: AppText.stop) }
                        .buttonStyle(GraphiteButtonStyle())
                }
                if let action = board.action {
                    Button(action: actions.action) { Text(verbatim: action) }
                        .buttonStyle(GraphiteButtonStyle(primary: board.actionEnabled))
                        .disabled(!board.actionEnabled)
                        .opacity(board.actionEnabled ? 1 : 0.5)
                }
            }
            .padding(14)
        }
    }

    private var symbol: String {
        switch board.step {
        case .speech: "waveform"
        case .model: "key"
        default: "note.text"
        }
    }
}
