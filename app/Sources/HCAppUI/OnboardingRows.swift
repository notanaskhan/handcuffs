import HCAppCore
import SwiftUI

/// The permissions list (the mockup's raised group box): an SF Symbol, the name, a plain reason, then either a
/// green "On" tick or the row's button (accent on the next one to do). A row that was asked for and is still
/// off offers "On in Settings but not ticking?", which opens the remove-and-re-add steps.
struct PermissionList: View {
    let rows: [OnboardingBoard.Row]
    let actions: OnboardingActions

    var body: some View {
        GraphiteGroup {
            ForEach(Array(rows.enumerated()), id: \.offset) { index, row in
                if index > 0 { Rectangle().fill(Color.gHairline).frame(height: 1) }
                PermissionRow(row: row, actions: actions)
            }
        }
    }
}

struct PermissionRow: View {
    let row: OnboardingBoard.Row
    let actions: OnboardingActions

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: Self.symbol(row.permission))
                .font(.system(size: 15)).foregroundStyle(Color.gText2).frame(width: 22).padding(.top, 1)
            VStack(alignment: .leading, spacing: 2) {
                Text(verbatim: row.title).font(.system(size: 13, weight: .semibold)).foregroundStyle(
                    Color.gText)
                Text(verbatim: row.reason).font(.system(size: 12)).foregroundStyle(Color.gText2)
                    .fixedSize(horizontal: false, vertical: true)
                if let note = row.note {
                    Text(verbatim: note).font(.system(size: 11)).foregroundStyle(Color.gText2)
                        .fixedSize(horizontal: false, vertical: true).padding(.top, 2)
                }
                if let link = row.helpLink {
                    Button(action: { actions.help(row.permission) }) {
                        Text(verbatim: link).font(.system(size: 11, weight: .medium)).foregroundStyle(
                            Color.gText
                        )
                        .underline()
                    }
                    .buttonStyle(.plain).padding(.top, 2)
                }
                ForEach(Array(row.helpSteps.enumerated()), id: \.offset) { index, step in
                    HStack(alignment: .top, spacing: 6) {
                        Text(verbatim: "\(index + 1).").font(.system(size: 11, weight: .medium))
                            .foregroundStyle(Color.gText2)
                        Text(verbatim: step).font(.system(size: 11)).foregroundStyle(Color.gText)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            Spacer(minLength: 8)
            if row.on {
                Label {
                    Text(verbatim: AppText.permissionOn).font(.system(size: 13, weight: .medium))
                } icon: {
                    Image(systemName: "checkmark.circle.fill")
                }
                .foregroundStyle(Color.gSuccess)
                .accessibilityLabel("\(row.title) is on")
            } else if let button = row.button {
                Button(action: { actions.permission(row.permission) }) { Text(verbatim: button) }
                    .buttonStyle(GraphiteButtonStyle(primary: row.primary))
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 11)
    }

    static func symbol(_ permission: Permission) -> String {
        switch permission {
        case .accessibility: "hand.point.up.left"
        case .inputMonitoring: "keyboard"
        case .screenRecording: "rectangle.dashed"
        case .microphone: "mic"
        }
    }
}
