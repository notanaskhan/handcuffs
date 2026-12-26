import Testing

@testable import HCAppCore

/// fix-actions (launch test 2026-12-26): the bar said "Pick an app for the task" and dropped the submission
/// when it was opened over handcuffs' own window (nothing to capture), and some submissions needed a second
/// click (refused "Starting…" while the brain restarted, or "Already listening." between utterances).
@Suite struct TaskBarTargetTests {
    @Test func aBarOpenedOverHandcuffsShowsTheFrontAppThenSendsOnTheNextSubmit() {
        let rig = BarRig(front: Apps.us)
        rig.ready()
        rig.open()
        #expect(rig.model.target == nil)
        rig.workspace.front = Apps.notes  // the user's app is in front again by the time they submit
        rig.type("add bread")
        #expect(rig.host.sent.isEmpty && rig.model.target == Apps.notes)  // shown, not sent (security review)
        #expect(rig.model.notice == AppText.confirmTarget("Notes") && rig.model.field == "add bread")
        #expect(rig.view.targetLine == AppText.target("Notes"))
        rig.workspace.front = Apps.fixture  // never re-resolved once shown
        rig.driver.handle(.submit)
        #expect(
            rig.host.sent == [.task(id: "tsk_0000000000000001", text: "add bread", app: Apps.notes.bundleID)])
    }

    @Test func aBarOpenedOverHandcuffsAfterATaskKeepsThatTasksApp() {
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type("add bread")
        rig.model.task(result("tsk_0000000000000001", .done))
        _ = rig.model.close()
        rig.workspace.front = Apps.us  // the step panel was clicked: handcuffs is in front
        rig.open()
        #expect(rig.model.target == Apps.notes && rig.view.submitEnabled && rig.view.reason == nil)
        rig.type("add milk")
        #expect(
            rig.host.sent.last
                == .task(id: "tsk_0000000000000002", text: "add milk", app: Apps.notes.bundleID))
    }

    @Test func theLastAppIsNeverUsedOnceItQuit() {
        let rig = BarRig()
        rig.ready()
        rig.open()
        rig.type("add bread")
        rig.model.task(result("tsk_0000000000000001", .done))
        _ = rig.model.close()
        rig.workspace.front = Apps.us
        rig.workspace.dead = [Apps.notes.pid]
        rig.open()
        #expect(rig.model.target == nil && !rig.view.submitEnabled && rig.view.reason == AppText.noTarget)
        rig.type("add milk")
        #expect(rig.host.sent.count == 1 && rig.model.notice == AppText.noTarget)
    }

    @Test func aTaskTypedWhileStartingRunsOnceReady() {
        let rig = BarRig()
        rig.model.snapshot(BarRig.snap(.starting))
        rig.open()
        rig.type("add bread")
        #expect(rig.host.sent.isEmpty && rig.model.notice == AppText.queuedUntilReady)
        rig.driver.perform(rig.model.flushQueued())
        #expect(rig.host.sent.isEmpty)  // still starting
        rig.ready()
        rig.driver.perform(rig.model.flushQueued())
        #expect(
            rig.host.sent == [.task(id: "tsk_0000000000000001", text: "add bread", app: Apps.notes.bundleID)])
        rig.driver.perform(rig.model.flushQueued())
        #expect(rig.host.sent.count == 1)  // sent once
    }

    @Test func aQueuedTaskGoesToTheAppShownWhenItWasQueued() {
        let rig = BarRig()
        rig.model.snapshot(BarRig.snap(.starting))
        rig.open()
        rig.type("add bread")
        rig.model.chooseTarget(rig.model.targets.firstIndex(of: Apps.fixture)!)
        rig.workspace.front = Apps.fixture
        rig.ready()
        rig.driver.perform(rig.model.flushQueued())
        #expect(
            rig.host.sent == [.task(id: "tsk_0000000000000001", text: "add bread", app: Apps.notes.bundleID)])
    }

    @Test func nothingIsQueuedWithoutATarget() {
        let rig = BarRig(front: Apps.us)
        rig.model.snapshot(BarRig.snap(.starting))
        rig.open()
        rig.type("add bread")
        #expect(rig.model.queued == nil && rig.model.notice == AppText.starting)
    }

    @Test func aQueuedTaskIsDroppedWhenTheBrainFails() {
        let rig = BarRig()
        rig.model.snapshot(BarRig.snap(.starting))
        rig.open()
        rig.type("add bread")
        rig.model.snapshot(BarRig.snap(.failed(.noBrain)))
        rig.driver.perform(rig.model.flushQueued())
        rig.ready()
        rig.driver.perform(rig.model.flushQueued())
        #expect(rig.host.sent.isEmpty && rig.model.queued == nil)
    }
}
