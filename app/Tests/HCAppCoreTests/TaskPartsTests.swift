import Testing

@testable import HCAppCore

/// F180: the bar's pure parts (input cleaning, target rule, submit rule, line templates, ids).
@Suite struct TaskInputTests {
    @Test(arguments: [
        ("  hi  ", "hi"), ("a\nb", "a b"), ("a\r\nb", "a b"), ("a\t\tb", "a b"), ("a\u{0000}b", "ab"),
        ("a\u{001B}b", "ab"), ("a\u{007F}b", "ab"), ("a\u{009B}b", "ab"), ("a\u{202A}b\u{202E}", "ab"),
        ("\u{2066}a\u{2069}", "a"), ("a\u{200E}\u{200F}b", "ab"), ("a\u{061C}b", "ab"), ("\u{FEFF}a", "a"),
        ("e\u{0301}", "e\u{0301}"), ("\u{1F600}", "\u{1F600}"),
    ])
    func cleaning(_ pair: (String, String)) {  // M3
        #expect(TaskInput.clean(pair.0) == pair.1)
    }

    @Test func lengthIsCountedInScalars() {  // M4
        let emoji = String(repeating: "\u{1F600}", count: 2000)  // 2000 scalars, 4000 UTF-16 units
        #expect(TaskInput.check(emoji) == .ok(emoji))
        #expect(TaskInput.check(emoji + "a") == .tooLong)
        let combining = String(repeating: "e\u{0301}", count: 1000)  // 1000 graphemes, 2000 scalars
        #expect(TaskInput.check(combining) == .ok(combining))
        #expect(TaskInput.check(combining + "\u{0301}") == .tooLong)
    }

    @Test func emptyAfterCleaning() {  // M5
        for text in ["", " ", "\n\n", "\u{202E}", "\u{0007}\t"] { #expect(TaskInput.check(text) == .empty) }
    }
}

@Suite struct TaskTargetTests {
    @Test func filterSortAndCap() {
        let many = (0..<40).map {
            TaskApp(pid: Int32(300 + $0), bundleID: "com.example.a\($0)", name: "App \($0)", isRegular: true)
        }
        let choices = TaskTarget.choices(many + [Apps.us, Apps.agent], selfIDs: [])
        #expect(
            choices.count == TaskTarget.maxChoices && !choices.contains(Apps.us)
                && !choices.contains(Apps.agent))
        let names = choices.map { AppText.sanitise($0.name).lowercased() }
        #expect(names == names.sorted())
    }

    @Test func capture() {
        #expect(TaskTarget.capture(Apps.notes, selfIDs: []) == Apps.notes)
        #expect(TaskTarget.capture(Apps.us, selfIDs: []) == nil)  // the placeholder id is always ours (M2)
        #expect(TaskTarget.capture(Apps.usReal, selfIDs: ["com.example.handcuffs"]) == nil)
        #expect(TaskTarget.capture(nil, selfIDs: []) == nil)
    }
}

@Suite struct SubmitRuleTests {
    static let phases: [SessionHost.Phase] = [
        .starting, .ready, .working(app: "Notes"), .stopping, .failed(.noBrain), .failed(.wontStart),
        .otherSession, .quitting,
    ]

    @Test(arguments: phases)
    func onlyReadyWithNothingPendingSends(_ phase: SessionHost.Phase) {  // M6
        // F185: ready or working with nothing pending sends; with a task pending it replaces (never a plain send).
        let free = SubmitRule.decide(phase: phase, pending: nil)
        let open = phase == .ready || phase == .working(app: "Notes")
        #expect((free == .send) == open)
        for sawWork in [false, true] {
            let decision = SubmitRule.decide(phase: phase, pending: .init(id: "tsk_x", sawWork: sawWork))
            #expect(decision != .send && (decision == .replace) == open)
        }
    }

    @Test func fixedLines() {  // F185: working sends, and a pending task is replaced (no "Busy" / "Sending…")
        #expect(SubmitRule.decide(phase: .starting, pending: nil) == .refuse(AppText.starting))
        #expect(SubmitRule.decide(phase: .working(app: "x"), pending: nil) == .send)
        #expect(SubmitRule.decide(phase: .stopping, pending: nil) == .refuse(AppText.stopping))
        #expect(SubmitRule.decide(phase: .failed(.noBrain), pending: nil) == .refuse(AppText.brainNotRunning))
        #expect(SubmitRule.decide(phase: .otherSession, pending: nil) == .refuse(AppText.otherSession))
        #expect(SubmitRule.decide(phase: .quitting, pending: nil) == .refuse(AppText.quitting))
        #expect(SubmitRule.decide(phase: .ready, pending: .init(id: "t")) == .replace)
        #expect(SubmitRule.decide(phase: .ready, pending: .init(id: "t", sawWork: true)) == .replace)
    }
}

@Suite struct TaskLinesTests {
    static func r(_ outcome: AppChannelCodec.Outcome, _ reason: AppChannelCodec.Reason? = nil)
        -> AppChannelCodec.TaskResult
    {
        AppChannelCodec.TaskResult(
            task: "t", agent: "agt_cli", outcome: outcome, reason: reason, planned: 3, denied: 1)
    }

    @Test func resultsUseFixedTemplatesAndNeverSayDoneInRehearsal() {
        #expect(
            TaskLines.result(Self.r(.done), mode: .rehearsal)
                == "Planned 3 steps. Nothing was sent (Rehearsal).")
        #expect(
            TaskLines.result(Self.r(.partial), mode: .rehearsal)
                == "Planned 3 steps, 1 not allowed. Nothing was sent.")
        #expect(TaskLines.result(Self.r(.stopped), mode: .rehearsal) == AppText.stopped)
        #expect(
            TaskLines.result(Self.r(.cancelled, .confirmUnavailable), mode: .rehearsal)
                == AppText.cancelledConfirm)
        #expect(
            TaskLines.result(Self.r(.cancelled, .needsAnswer), mode: .rehearsal) == AppText.cancelledAnswer)
        #expect(TaskLines.result(Self.r(.failed, .busy), mode: .rehearsal) == AppText.busyResult)
        #expect(
            TaskLines.result(Self.r(.failed, .gaveUp), mode: .rehearsal)
                == "Could not do it: the agent gave up")
        for outcome in AppChannelCodec.Outcome.allCases {
            for reason in AppChannelCodec.Reason.allCases + [nil] {
                let line = TaskLines.result(Self.r(outcome, reason), mode: .rehearsal)
                #expect(!line.contains("Done") && !line.isEmpty)
            }
        }
    }

    /// Live finding 2026-12-18: an off-stage or unreachable target and a client without Accessibility each say
    /// what to do, never "the connection to the app was lost".
    @Test func unreachableAndNotTrustedSayWhatToDo() {
        #expect(
            TaskLines.result(Self.r(.failed, .unreachable), mode: .rehearsal)
                == "Could not do it: the app's window isn't showing right now — bring it on screen and try again"
        )
        #expect(
            TaskLines.result(Self.r(.failed, .notTrusted), mode: .rehearsal)
                == "Could not do it: handcuffs doesn't have Accessibility access — turn it on in System Settings"
        )
        #expect(
            TaskLines.result(Self.r(.failed, .clientLost), mode: .rehearsal)
                == "Could not do it: the connection to the app was lost")
    }

    @Test func everyReasonHasItsOwnText() {
        let texts = AppChannelCodec.Reason.allCases.map { TaskLines.why($0) }
        #expect(Set(texts).count == texts.count)
    }

    @Test func progressTemplates() {
        func p(_ verb: AppChannelCodec.Verb, _ kind: AppChannelCodec.Kind, _ label: String?) -> String {
            TaskLines.progress(
                AppChannelCodec.Progress(
                    task: "t", agent: "agt_cli", app: "a.b", step: 4, verb: verb, kind: kind, label: label))
        }
        #expect(p(.tap, .wouldDo, "Send") == "4. Would click \"Send\"")
        #expect(p(.put, .wouldDo, nil) == "4. Would type into (hidden)")
        #expect(p(.tap, .denied, "Delete") == "4. Not allowed: click \"Delete\"")
        #expect(p(.tap, .wouldHeadsUp, "Go") == "4. Would give a heads-up before: click \"Go\"")
        #expect(p(.say, .wouldDo, nil) == "4. Would say something")
        #expect(p(.launch, .wouldDo, nil) == "4. Would open an app")
    }
}

@Suite struct TaskIDTests {
    @Test func randomIDsAreValidAndDistinct() {
        let source = RandomTaskIDs()
        let ids = (0..<200).map { _ in source.next() }
        #expect(Set(ids).count == 200 && ids.allSatisfy(AppChannelCodec.isTaskID))
        #expect(ids.allSatisfy { $0.count == 4 + RandomTaskIDs.length })
    }
}
