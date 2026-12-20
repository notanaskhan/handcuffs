import Testing

@testable import HCAppCore

/// F180 (Rev 2 R5): the host's task side. A task goes out only while ready or working (F185); a full outbox
/// refuses it; progress, result and each tree's end reach `onTask`; an invalid line stops the tree (and the bar
/// then says Stopped).
@Suite struct TaskRouterTests {
    static let task = AppChannelCodec.AppMessage.task(
        id: "tsk_0000000000000001", text: "hi", app: "com.apple.Notes")

    @Test func submitRefusedUnlessReadyOrWorking() {  // F185: a task while working goes out (it replaces)
        let rig = Rig()
        #expect(!rig.host.submit(Self.task))  // no tree
        rig.host.start()
        #expect(!rig.host.submit(Self.task))  // starting
        rig.launcher.channel.state(.ready, seq: 1)
        #expect(rig.host.submit(Self.task) && rig.launcher.channel.sent == [Self.task])
        rig.launcher.channel.state(.working, seq: 2, app: "Notes")
        #expect(rig.host.submit(Self.task) && rig.launcher.channel.sent == [Self.task, Self.task])
        rig.launcher.channel.state(.ready, seq: 3)
        rig.host.stop()
        #expect(!rig.host.submit(Self.task))  // stopping
        #expect(!rig.host.submit(.stop))  // only tasks
    }

    @Test func outboxFullRefusesTask() {
        let rig = Rig()
        rig.ready()
        rig.launcher.channel.refuse = true
        #expect(!rig.host.submit(Self.task))
    }

    @Test func progressResultAndTreeEndsReachTheBar() {
        let rig = Rig()
        var events: [TaskEvent] = []
        rig.host.onTask = { events.append($0) }
        rig.ready()
        let p = progress("tsk_0000000000000001", step: 1)
        let r = result("tsk_0000000000000001", .done)
        if case .brain(let message) = p { rig.launcher.channel.deliver(message) }
        if case .brain(let message) = r { rig.launcher.channel.deliver(message) }
        rig.launcher.channel.deliver(.ended(.stopped))
        rig.launcher.exit(rig.launcher.lastPid)
        rig.scheduler.advance(0.1)
        #expect(events == [p, r, .treeEnded(.stopped, stopIssued: false)])
        #expect(rig.launcher.specs.count == 2)  // the F101 respawn is unchanged
    }

    @Test func invalidProgressStopsTreeAndTheBarSaysStopped() {
        let rig = Rig()
        let bar = BarRig()
        rig.host.onTask = { bar.model.task($0) }
        rig.ready()
        bar.ready()
        bar.open()
        bar.type("go")
        rig.launcher.channel.onInvalid?()  // what TreeChannel calls for a malformed progress line
        #expect(rig.launcher.stop.writes == 1)
        rig.launcher.exit(rig.launcher.lastPid)
        rig.scheduler.advance(0.1)
        #expect(bar.model.lines == [AppText.stopped] && bar.model.pending == nil)
    }
}
