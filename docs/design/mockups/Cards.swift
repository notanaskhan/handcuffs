// Design mockups only. Confirmation card, done + undo, human-sentence error, one onboarding screen.
import SwiftUI

struct ConfirmCard: View {
    let t: Theme
    var body: some View {
        Panel(t: t, width: 340) {
            VStack(alignment: .leading, spacing: 12) {
                HStack(spacing: 10) {
                    CharacterView(dir: t.dir, state: .needsYou, size: 26, ink: t.text, cut: t.surface, badge: t.accent)
                    VStack(alignment: .leading, spacing: 1) {
                        Text("Atlas wants to send this email").font(t.voice(t.dir == .ink ? 16 : 14, .semibold)).foregroundStyle(t.text)
                        HStack(spacing: 5) {
                            Image(systemName: "envelope.fill").font(.system(size: 10)).foregroundStyle(t.text2)
                            Text("Mail").font(t.ui(12)).foregroundStyle(t.text2)
                        }
                    }
                }
                VStack(alignment: .leading, spacing: 3) {
                    Text("action: click \u{201C}Send\u{201D}").font(.system(size: 11.5, design: .monospaced)).foregroundStyle(t.text)
                    Text("why: sending is always asked").font(.system(size: 11.5, design: .monospaced)).foregroundStyle(t.text2)
                }
                .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: t.controlRadius).fill(t.raised))
                Text("To Sam: \u{201C}Notes from today attached.\u{201D}").font(t.ui(12)).foregroundStyle(t.text2)
                if t.dir == .graphite {
                    HStack(spacing: 8) {
                        countdown
                        Spacer()
                        Btn(t: t, title: "Cancel")
                        Btn(t: t, title: "Allow", primary: true)
                    }
                } else {
                    HStack(spacing: 8) { Btn(t: t, title: "Cancel", full: true); Btn(t: t, title: "Allow", primary: true, full: true) }
                    countdown
                }
            }.padding(16)
        }
    }
    var countdown: some View {
        HStack(spacing: 6) {
            ZStack {
                Circle().stroke(t.hairline, lineWidth: 2)
                Circle().trim(from: 0, to: 0.65).stroke(t.text3, style: StrokeStyle(lineWidth: 2, lineCap: .round)).rotationEffect(.degrees(-90))
            }.frame(width: 12, height: 12)
            Text("Cancels in 13 s").font(t.ui(11)).foregroundStyle(t.text3).monospacedDigit()
        }
    }
}

struct DoneRow: View {
    let t: Theme
    var body: some View {
        Panel(t: t, width: 320) {
            VStack(spacing: 0) {
                HStack(spacing: 10) {
                    CharacterView(dir: t.dir, state: .done, size: 22, ink: t.success, cut: t.surface, badge: t.accent)
                    (Text("Done: ").foregroundStyle(t.text2) + Text("playing lo-fi music").foregroundStyle(t.text))
                        .font(t.voice(t.dir == .ink ? 15 : 13, .medium))
                    Spacer()
                    Text("Undo").font(t.ui(12, .semibold)).foregroundStyle(t.accent)
                        .padding(.horizontal, 10).frame(height: 24)
                        .background(RoundedRectangle(cornerRadius: t.controlRadius - 1).fill(t.accentSoft))
                }.padding(.horizontal, 12).frame(height: 46)
                GeometryReader { g in Rectangle().fill(t.accent.opacity(0.5)).frame(width: g.size.width * 0.62, height: 2) }.frame(height: 2)
            }
        }
    }
}

struct ErrorRow: View {
    let t: Theme
    var body: some View {
        Panel(t: t, width: 320) {
            HStack(alignment: .top, spacing: 10) {
                CharacterView(dir: t.dir, state: .stopped, size: 22, ink: t.text2, cut: t.surface, badge: t.accent)
                VStack(alignment: .leading, spacing: 4) {
                    Text("I couldn\u{2019}t find a search box in Chrome.").font(t.voice(t.dir == .ink ? 15 : 13, .medium)).foregroundStyle(t.text).fixedSize(horizontal: false, vertical: true)
                    Text("Nothing was typed. Try \u{201C}search YouTube for lo-fi\u{201D}.").font(t.ui(12)).foregroundStyle(t.text2).fixedSize(horizontal: false, vertical: true)
                    Btn(t: t, title: "Try again").padding(.top, 4)
                }
            }.padding(12)
        }
    }
}

struct OnboardingScreen: View {
    let t: Theme
    struct Perm { let icon, title, why, state: String }
    let perms = [
        Perm(icon: "hand.point.up.left", title: "Accessibility", why: "So Atlas can find buttons and fields, and click and type for you.", state: "ok"),
        Perm(icon: "rectangle.dashed", title: "Screen Recording", why: "So Atlas can see the app it\u{2019}s working in. Nothing is saved.", state: "open"),
        Perm(icon: "mic", title: "Microphone", why: "Only while you hold \u{2303}\u{2325}V. Atlas never listens otherwise.", state: "todo"),
    ]
    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 7) {
                ForEach(0..<3) { _ in Circle().fill(t.text.opacity(0.18)).frame(width: 11, height: 11) }
                Spacer()
                Text("3 of 5").font(t.ui(11, .medium)).foregroundStyle(t.text3)
            }.padding(.horizontal, 14).frame(height: 36)
            HStack(alignment: .top, spacing: 22) {
                if t.dir == .ink {
                    CharacterView(dir: t.dir, state: .idle, size: 56, ink: t.text, cut: t.surface, badge: t.accent).padding(.top, 4)
                }
                VStack(alignment: .leading, spacing: 6) {
                    if t.dir == .graphite {
                        CharacterView(dir: t.dir, state: .idle, size: 40, ink: t.text, cut: t.surface, badge: t.accent).padding(.bottom, 6)
                    }
                    Text("Let Atlas see and act").font(t.voice(t.dir == .ink ? 26 : 22, t.dir == .ink ? .regular : .bold)).foregroundStyle(t.text)
                    Text("Three macOS permissions. Each one opens the right page in System Settings and ticks itself when it\u{2019}s on.")
                        .font(t.ui(13)).foregroundStyle(t.text2).fixedSize(horizontal: false, vertical: true)
                    VStack(spacing: 0) {
                        ForEach(Array(perms.enumerated()), id: \.offset) { i, p in
                            row(p)
                            if i < perms.count - 1 { Rectangle().fill(t.hairline).frame(height: 1) }
                        }
                    }
                    .background(RoundedRectangle(cornerRadius: t.dir == .graphite ? 10 : 0).fill(t.dir == .graphite ? t.raised : .clear))
                    .overlay(alignment: .top) { if t.dir == .ink { Rectangle().fill(t.text.opacity(0.6)).frame(height: 1) } }
                    .padding(.top, 14)
                }
            }.padding(.horizontal, 32).padding(.top, 8)
            Spacer(minLength: 16)
            HStack { Btn(t: t, title: "Back"); Spacer(); Btn(t: t, title: "Continue", primary: true, dimmed: true) }
                .padding(.horizontal, 20).padding(.bottom, 18)
        }
        .frame(width: 600, height: 470)
        .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(t.surface))
        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(t.hairline))
        .shadow(color: .black.opacity(t.shadowOpacity), radius: 20, y: 10)
    }

    func row(_ p: Perm) -> some View {
        HStack(spacing: 12) {
            Image(systemName: p.icon).font(.system(size: 15)).foregroundStyle(t.text2).frame(width: 22)
            VStack(alignment: .leading, spacing: 2) {
                Text(p.title).font(t.ui(13, .semibold)).foregroundStyle(t.text)
                Text(p.why).font(t.ui(12)).foregroundStyle(t.text2).fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 8)
            switch p.state {
            case "ok":
                HStack(spacing: 4) {
                    Image(systemName: "checkmark.circle.fill").foregroundStyle(t.success)
                    Text("On").font(t.ui(12, .medium)).foregroundStyle(t.success)
                }
            case "open": Btn(t: t, title: "Open Settings", primary: true)
            default: Btn(t: t, title: "Open Settings")
            }
        }.padding(.horizontal, t.dir == .graphite ? 14 : 0).padding(.vertical, 12)
    }
}
