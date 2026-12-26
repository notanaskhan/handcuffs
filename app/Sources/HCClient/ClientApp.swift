import Darwin
import Foundation
import HCAccess
import HCAudio
import HCBridge
import HCInput
import HCOverlay
import HCProtocol
import HCReach
import HCStop

/// The `hc-client` program (F029): the bridge session from HCBridge plus the observe handler, on the real
/// read-only backends (RealWorkspace, RealAXCounter, RealAXBackend). Nothing is built before the token is
/// taken: `HCBridge.HCClient.main` calls the factory after that.
/// F034: the client's one `StopLatch` is built here and stops observe walks.
/// F035 (ADR 0020): the same latch goes to the one `StopController`, built by `StopTapMonitor` on the real
/// tap before the bridge connects (so the hello carries `stop_tap` only when it works). Its `onStop` is
/// `StopRelease.handler`, which hands the gesture to `SessionGuard.latched`: release, line, the acknowledger's
/// wire `stop`, then the AX flags. The heartbeat polls the monitor; a lost tap during Live ends it.
///
/// F036: one `LiveArming` per process feeds the journal, the stop tap and the guard; `LiveHandler` answers
/// `arm` (after the latch, Accessibility trust and the tap's `armRefusal()`), `disarm` and `act`.
///
/// F033, in this order, before the bridge connects: the one latch, ledger (journaled to this client's
/// held-input file, Live only) and `SessionGuard`; the exit signals; then the release replay of any held
/// keys an earlier client left. Every session end then goes through the guard: the brain's `onPeerLost`,
/// a handler error, a signal and the observe `terminate`.
///
/// F069 (ADR 0049): the character cursor (`OverlayHost`) hides first on every stop path (`ClientWiring`,
/// wired before the tap starts and the signal handlers exist), is prepared on main before the bridge task
/// exists (so the hello lists `overlay` only when it draws), and then owns the main thread (`park`).
///
/// F102 (ADR 0043): push-to-talk (`VoiceWiring.live`): the brain's `listen` drives the one ListenController on
/// the real mic and on-device recognizer; the stop path closes the mic right after the latch; the hello's
/// microphone permission and `on_device_stt` come from it without waiting.
///
/// F191 (ADR 0061): `AppsService` answers `apps` on its own queue, sharing the observe handler's Private mode
/// latch through a `queue.sync` hop; its log line carries counts only.
public enum ClientApp {
    public static func main() -> Never {
        let overlay = OverlayHost.live()
        HCBridge.HCClient.park(with: { overlay.park() })
        HCBridge.HCClient.main(handlers: { send in
            let environment = ProcessInfo.processInfo.environment
            let log: @Sendable (String) -> Void = { fputs($0 + "\n", stderr) }
            let workspace = RealWorkspace()
            let lookup = WorkspaceIdentity(workspace)
            let identity: @Sendable (Int32) -> AppIdentity? = { lookup.identity($0) }
            let store = HeldInputStore(
                directory: (SocketPath.resolve() as NSString).deletingLastPathComponent)
            let me = getpid()
            let writer = HeldInputContents.Writer(pid: me, startMs: ProcessFacts.startMillis(pid: me) ?? 0)
            // F036 (ADR 0030): the one Live state of this process (idle → armed → ended). The journal and the
            // stop tap read it lock-free; SessionGuard ends it on every stop; LiveHandler answers arm/disarm/act.
            let arming = LiveArming()
            let isLive: @Sendable () -> Bool = { arming.isLive }
            let journal = HeldInputJournal(
                store: store, writer: writer, isLive: isLive,
                identity: identity)
            let sink = RealEventSink()
            let latch = StopLatch()
            let ledger = StopRelease.ledger(
                sink: sink, latch: latch, processStart: ProcessFacts.processStart(pid:), journal: journal,
                isLive: isLive)
            let sessionGuard = SessionGuard(
                latch: latch, ledger: ledger, log: log,
                tell: StopRelease.acknowledger(send: send, log: log),
                exit: { code in Darwin.exit(code) }, arming: arming)
            ClientWiring.overlay(overlay, latch: latch, sessionGuard: sessionGuard)
            overlay.prepare(environment: environment, onQuit: ClientWiring.quit(sessionGuard))
            ExitSignals.install { signal in
                sessionGuard.leave(ExitSignals.exitCode(signal), reason: .signal)
            }
            CrashReplay.run(
                CrashReplay.Context(
                    store: store, processStart: ProcessFacts.processStart(pid:), identity: identity,
                    sink: sink, log: log,
                    record: {
                        ClientEventLog(directory: ClientEventLog.defaultDirectory(environment: environment))
                            .record($0)
                    }),
                enabled: CrashReplay.enabled(environment: environment))
            let privateMode = PrivateLatch(environment: environment)
            // F053 (ADR 0037): one ArmTag, SleepGap, FocusLease and HoldSlot per process, shared by the act path
            // and the bring-forward handler (BringForwardWiring: the F052 engine behind the F053 ladder).
            let privacyMirror = PrivacyMirror(privateMode)
            let armTag = ArmTag()
            let sleepGap = SleepGap()
            let focusLease = FocusLease()
            let holdSlot = HoldSlot(isLive: isLive, armTag: armTag)
            let fence = TaskFence()  // F185 (ADR 0051): one per process, shared by the act and bring paths
            let bringForward = BringForwardWiring.live(
                BringForwardWiring.Parts(
                    workspace: workspace, latch: latch, arming: arming, armTag: armTag, lease: focusLease,
                    hold: holdSlot, sleepGap: sleepGap, onSleep: { sessionGuard.stop(.sleep) },
                    privacy: privacyMirror, own: OwnApps.current(),
                    record: { report in
                        ClientEventLog(directory: ClientEventLog.defaultDirectory(environment: environment))
                            .recordBring(report)
                    }, fence: fence),
                send: send, log: log)
            sessionGuard.attach(afterDisarm: { bringForward.abort() })
            let probe = electronProbe(
                store: store, writer: writer, workspace: workspace, identity: identity, latch: latch,
                sessionGuard: sessionGuard, log: log, environment: environment,
                privateMode: privateMode.state != .off,
                alsoAfterRelease: { reason in bringForward.abort(reason: reason) })
            let service = ObserveService(
                workspace: workspace, counter: RealAXCounter(), backend: RealAXBackend(),
                clock: ContinuousClock(),
                send: { message in
                    if !send(message) {
                        fputs("handcuffs client: the observation could not be sent\n", stderr)
                    }
                },
                terminate: { code in sessionGuard.leave(code) },
                privateMode: privateMode,
                refused: { fputs("handcuffs client: observe refused (private mode)\n", stderr) },
                isStopped: { latch.isStopped },
                stopped: { fputs("handcuffs client: observe not sent (stopped)\n", stderr) },
                probe: probe.probe, privacyMirror: privacyMirror, language: Self.appLanguage,
                preActSpan: { code, micros in
                    ClientEventLog(directory: ClientEventLog.defaultDirectory(environment: environment))
                        .recordPreAct(code: code, us: micros)
                })
            probe.lease.startTicker(on: service.queue)
            service.own = OwnApps.current()  // F069: our own windows (the overlay) are never observed
            let frontLabels = LateLabels()  // bound once the live map exists (below)
            let voice = VoiceWiring.live(
                latch: latch, privacy: privateMode.state, send: send, labels: { frontLabels.current() },
                log: ClientEventLog(directory: ClientEventLog.defaultDirectory(environment: environment)))
            let release = StopRelease.handler(
                ledger: ledger, log: log, acknowledge: { sessionGuard.latched($0) })
            let monitor = StopTapMonitor(
                backend: StopTapMonitor.enabled(environment: environment) ? RealTapBackend() : nil,
                latch: latch,
                onStop: VoiceWiring.stopHandler(voice: voice, release: release),
                endLive: { sessionGuard.stop(.tapLost) }, isLive: isLive,
                secureInput: { RealSecureInput.isOn() })
            monitor.onUserInput = { holdSlot.noteTakeover() }  // F053: a user key or click during a hold
            monitor.onEscape = { voice.escape() }  // tap to start: Esc cancels the open utterance
            // vision-p2 (ADR 0076): the user's own input (never ours: pid or event-source marker) yields the
            // computer-use path at once and is told to the brain while Live (`user_activity`, ≤ every 250 ms).
            let activityWorkspace = SendableWorkspace(workspace)
            let activityFront = RealFrontmost()
            let screenOwner = CuWiring.screenOwner(
                arming: arming,
                frontBundle: {
                    activityFront.ax().flatMap { activityWorkspace.base.runningApp(pid: $0)?.bundleID }
                }, own: OwnApps.current(), workspace: activityWorkspace,
                send: { message in _ = send(message) })
            monitor.onActivity = { screenOwner.note($0) }
            monitor.onModifier = { screenOwner.noteModifier($0, down: $1, ours: $2) }
            monitor.start()
            // F101 (ADR 0032): in a menu-bar app tree, the app's Stop reaches the gesture's path directly.
            appStopLine(environment: environment, monitor: monitor, sessionGuard: sessionGuard)
            let trust = RealAXFlagBackend()  // AXIsProcessTrusted(), never prompts (F065's one trust read)
            // F049: the act path (ladder + executor) on the observe queue, fed by each observation's step facts.
            let steps = StepRecords()
            let frontmost = RealFrontmost()
            service.steps = steps
            let windows = SendableWorkspace(workspace)
            service.stepFacts = (
                frontmost: { frontmost.ax() }, bounds: { PreActBounds.of(windows.base.windows(pid: $0)) }
            )
            // F053: every observe (turn or step) during a hold reads the front; another app marks it moved away.
            service.frontWatch = { if holdSlot.isHolding { holdSlot.noteFront(frontmost.ax()) } }
            let acts = ActWiring.live(
                ActWiring.Parts(
                    latch: latch, arming: arming, ledger: ledger, workspace: workspace,
                    privacy: privacyMirror,
                    own: OwnApps.current(), steps: steps, service: service,
                    bringForwardInProgress: { bringForward.inProgress },
                    endLive: { sessionGuard.stop(.error) },
                    onSleep: { sessionGuard.stop(.sleep) }, armTag: armTag, sleepGap: sleepGap,
                    lease: focusLease, hold: holdSlot, fence: fence))
            // vision-core (ADR 0073): screen / hit_test / input on its own queue; input through the same ledger,
            // latch, Live state, arm tag and task fence as `act`.
            let cu = CuWiring.live(
                CuWiring.Parts(
                    latch: latch, arming: arming, armTag: armTag, ledger: ledger, workspace: workspace,
                    privacy: privacyMirror, own: OwnApps.current(), fence: fence,
                    send: { message in
                        if !send(message) {
                            fputs("handcuffs client: a screen answer could not be sent\n", stderr)
                        }
                    }, screen: screenOwner))
            // ADR 0082: Chromium's fuller accessibility tree on the same lease (recorded, idle, stop/exit, replay).
            let webFacts = WorkspaceFacts(workspace)
            cu.webFlag = CuWebFlag(
                lease: probe.lease, backend: RealAXFlagBackend(), appFacts: { webFacts.app($0) },
                own: OwnApps.current(), tree: CuWiring.webTree,
                sleepMs: { Thread.sleep(forTimeInterval: Double($0) / 1000) },
                privateMode: { privacyMirror.state != .off },
                newSetsOff: ElectronProbe.offSwitch(environment: environment))
            cu.map?.webFlag = cu.webFlag  // live map: pass C reads with the fuller tree
            // 2026-12-26: the front app's map labels as on-device speech hints; fresh ones when the front app
            // changes mid-utterance.
            let hintFront = RealFrontmost()
            frontLabels.set(
                SpeechHintWiring.frontLabels(
                    store: cu.map?.store, front: { hintFront.ax() },
                    privateOn: { privacyMirror.state != .off }, privateWindow: cu.world.privateWindow))
            _ = SpeechHintWiring.watchFront(
                listening: { !voice.controller.isIdle }, front: { hintFront.ax() },
                changed: { voice.controller.refreshHints() })
            // F185: a new task replaced the agent's running one (fence, release, hold, ack; never a stop).
            let taskCancel = TaskCancelHandler(
                fence: fence, actQueue: acts.queue, ledger: ledger, bringQueue: bringForward.queue,
                cuQueue: cu.queue,
                cancelHold: { agent, atNs in bringForward.cancel(agent: agent, atNs: atNs) },
                stopAll: { sessionGuard.stop(.error) }, send: send, log: log)
            let apps = AppsService(
                builder: AppCatalogBuilder.live(), latch: service,
                send: { message in
                    if !send(message) { fputs("handcuffs client: the app list could not be sent\n", stderr) }
                },
                log: log, isStopped: { latch.isStopped })
            let live = LiveHandler(
                latch: latch, arming: arming, armRefusal: { monitor.armRefusal() },
                trusted: { trust.isTrusted() }, send: send, disarmed: { sessionGuard.disarmed() },
                reachable: { body in service.queue.sync { service.preAct(body.app) == .reachable } },
                log: log,
                acts: acts)
            return SessionHandlers(
                onMessage: sessionGuard.dispatch { message in
                    service.handle(message)
                    bringForward.handle(message)
                    live.handle(message)
                    taskCancel.handle(message)
                    apps.handle(message)  // F191: read-only, Private mode refuses before any listing
                    cu.handle(message)  // vision-core: screen, hit_test, input
                    overlay.handle(message)
                    voice.handle(message)
                },
                onPeerLost: { reason in sessionGuard.peerLost(reason) },
                onStarted: { close in sessionGuard.attach(close: close) },
                tap: {
                    acts.heartbeat()  // F049 V4: the sleep gap, at every heartbeat
                    return monitor.state()
                },
                capabilities: {
                    monitor.capabilities() + voice.capabilities + (overlay.started ? [.overlay] : [])
                },
                microphone: { voice.microphone })
        })
    }

    /// F101: watch the app's stop line, if this client is in an app tree (before the bridge connects, so a stop
    /// written during start-up acts first). An unusable line ends the client: a dead Stop button must not run.
    static func appStopLine(
        environment: [String: String], monitor: StopTapMonitor, sessionGuard: SessionGuard
    ) {
        switch AppStopLine.take(environment: environment) {
        case .absent:
            return
        case .unusable:
            fputs(AppStopLine.unusableText, stderr)
            Darwin.exit(AppStopLine.unusableExit)
        case .line(let fd):
            AppStopLine.open(fd).watch(
                queue: DispatchQueue(label: "handcuffs.stop.app-line", qos: .userInteractive),
                onStop: { monitor.manualStop() },
                onGone: { sessionGuard.leave(AppStopLine.appGoneExit, reason: .manual) })
        }
    }

    /// F179 (b): the target app's own language (`AppLanguage`), nil for Electron apps.
    static let appLanguage: @Sendable (RunningApp) -> String? = { app in
        AppLanguage.resolve(
            app: app, electron: ElectronDetect.isElectron(bundlePath: app.bundlePath, fs: RealBundleFS()),
            facts: RealLanguageFacts())
    }

    /// F065 (ADR 0017): the real AX flag backend, the replay of an earlier client's unbalanced writes (right
    /// after `CrashReplay`, before the bridge connects, same off switch), the lease released by every stop
    /// and exit through the guard's after-release step, and the probe the observe handler consults.
    static func electronProbe(
        store: HeldInputStore, writer: HeldInputContents.Writer, workspace: RealWorkspace,
        identity: @escaping @Sendable (Int32) -> AppIdentity?, latch: StopLatch, sessionGuard: SessionGuard,
        log: @escaping @Sendable (String) -> Void, environment: [String: String], privateMode: Bool,
        alsoAfterRelease: @escaping @Sendable (StopReason) -> Void
    ) -> (probe: ElectronProbe, lease: AXFlagLease) {
        let backend = RealAXFlagBackend()
        let facts = WorkspaceFacts(workspace)
        let own = OwnApps.current()
        AXFlagReplay.run(
            AXFlagReplay.Context(
                store: store, processStart: ProcessFacts.processStart(pid:),
                appFacts: { facts.app($0) }, fs: RealBundleFS(), backend: backend, own: own, log: log,
                record: {
                    ClientEventLog(directory: ClientEventLog.defaultDirectory(environment: environment))
                        .recordFlags($0)
                }),
            enabled: CrashReplay.enabled(environment: environment), privateMode: privateMode,
            assistiveOn: AssistiveTech.voiceOverOn)
        let clock = ContinuousClock()
        let origin = clock.now
        let now: @Sendable () -> Duration = { origin.duration(to: clock.now) }
        let lease = AXFlagLease(
            backend: backend, records: AXFlagJournal(store: store, writer: writer), identity: identity,
            now: now,
            isStopped: { latch.isStopped }, assistiveOn: AssistiveTech.voiceOverOn)
        // F052: then any bring-forward in flight is stopped and the user's app put back.
        sessionGuard.attach(afterRelease: { reason in
            lease.releaseAll(reason)
            alsoAfterRelease(reason)
        })
        let probe = ElectronProbe(
            lease: lease, backend: backend, fs: RealBundleFS(), appFacts: { facts.app($0) }, own: own,
            now: now,
            newSetsOff: ElectronProbe.offSwitch(environment: environment))
        return (probe, lease)
    }
}

/// A workspace's `RunningApp` facts behind a `@Sendable` closure (the real workspace reads
/// `NSRunningApplication`, which is safe off the main thread).
struct WorkspaceFacts<Workspace: WorkspaceBackend>: @unchecked Sendable {
    let workspace: Workspace

    init(_ workspace: Workspace) {
        self.workspace = workspace
    }

    func app(_ pid: Int32) -> RunningApp? { workspace.runningApp(pid: pid) }
}
