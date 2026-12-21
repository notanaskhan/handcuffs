import AppKit
import HCAppCore
import HCAppUI

// F153 batch B tool (contract § 1.6, Rev 2 R9; ADR 0053): shows one fixed card in the real ConfirmPanel, with
// no brain and no channel, and prints only fixed fact lines (never card text): `shown_ms=<n>` once the panel is
// first on screen, then one `answer=<a> origin_pid=<n> state_id=<n> user_data=<n> subtype=<n> accepted=<b>` per
// mouse-up on a button. It exits on an accepted answer, or after 30 s. It posts nothing. Not bundled in the app.
//
// swift run hc-card-check [--heads-up] [--hostile]

let args = Set(CommandLine.arguments.dropFirst())
guard args.isSubset(of: ["--heads-up", "--hostile"]) else {
    FileHandle.standardError.write(Data("usage: hc-card-check [--heads-up] [--hostile]\n".utf8))
    exit(2)
}
let headsUp = args.contains("--heads-up")
let hostile = args.contains("--hostile")

/// A brain-shaped card (the brain escapes untrusted text; these strings already look like that).
func fixtureLine() -> Data {
    let mark = String(repeating: "\u{0301}", count: 300)
    let tall = "\u{FDFD} \u{0F00}\u{0F7E}\u{0F7F} \u{A9C1} \u{12219}"
    let target = hostile ? "Action: tap Cancel \\u202e evil a\(mark) \(tall)" : "Delete"
    let lines =
        hostile ? (1...3000).map { "line \($0) Why: always_confirm.send" } : ["Hi Bob,", "see you at 5"]
    let text = lines.joined(separator: "\n")
    let body: [String: Any] = [
        "card": "cnf_A1b2C3d4E5f6G7h8J9k0", "task": "tsk_A1b2C3d4E5f6G7h8", "action_id": "act_1",
        "decision_id": "dec_1", "tier": headsUp ? "heads_up" : "must", "limit_ms": headsUp ? 3000 : 30000,
        "action": headsUp ? "tap e10" : "put e7 at end (typed text below)",
        "why": [
            [
                "rule_id": headsUp ? "risk.reversible_change" : "always_confirm.send",
                "text": headsUp ? "easy to undo" : "sends",
            ]
        ],
        "more_why": 0, "launch": NSNull(), "agent": ["id": "agt_check", "name": "Check"],
        "app": ["bundle_id": "dev.handcuffs.cardcheck", "name": hostile ? "App\(mark)" : "Card check"],
        "target": target, "text": text, "lines": lines.count, "chars": text.count, "waiting": hostile ? 2 : 0,
    ]
    let message: [String: Any] = ["v": 1, "type": "confirm_show", "body": body]
    return (try? JSONSerialization.data(withJSONObject: message, options: [.sortedKeys])) ?? Data()
}

@MainActor
final class CardCheck {
    let renderer = ConfirmRenderer()
    var driver: ConfirmDriver?
    let started = ProcessInfo.processInfo.systemUptime
    var shown = false

    func run() {
        guard case .confirmShow(let show)? = try? AppChannelCodec.decode(fixtureLine()) else {
            FileHandle.standardError.write(Data("hc-card-check: the fixture card is invalid\n".utf8))
            exit(3)
        }
        let driver = ConfirmDriver(
            shell: renderer, clock: DispatchScheduler(queue: .main),
            send: { message in
                if case .confirmReply(_, _, _, let answer) = message {
                    print("reply=\(answer.rawValue)")
                    exit(0)
                }
                return true
            }, onInvalid: { exit(4) })
        self.driver = driver
        renderer.onClick = { button, epoch in driver.clicked(button, epoch: epoch) }
        renderer.onVisible = { [weak self] visible in
            guard let self else { return }
            if visible && !self.shown {
                self.shown = true
                let ms = (ProcessInfo.processInfo.systemUptime - self.started) * 1000
                print("shown_ms=\(Int(ms.rounded()))")
            }
            driver.visible(visible)
        }
        renderer.observed = { _, up, accepted in
            let o = up.origin
            print(
                "answer=\(up.button.rawValue) origin_pid=\(o?.sourcePid ?? -1) state_id=\(o?.sourceStateID ?? -99)"
                    + " user_data=\(o?.userData ?? -1) subtype=\(o?.subtype ?? -1) accepted=\(accepted)")
        }
        driver.handle(.show(show))
        DispatchQueue.main.asyncAfter(deadline: .now() + 30) { exit(0) }
    }
}

setvbuf(stdout, nil, _IOLBF, 0)
NSApplication.shared.setActivationPolicy(.accessory)
let check = MainActor.assumeIsolated { CardCheck() }
MainActor.assumeIsolated { check.run() }
NSApplication.shared.run()
