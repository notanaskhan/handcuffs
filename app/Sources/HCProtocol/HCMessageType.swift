/// The v1 message types (envelope `type` enum; F053 v1.5 added `bring_back`, `bring_back_done`; F102 v1.7
/// `listen`, `listen_status`; F185 v1.9 `task_cancel`, `task_cancelled`). Each has a schema
/// `messages/<type>.schema.json` and a case in `HCBody`; tests check both directions.
public enum HCMessageType: String, Codable, Sendable, CaseIterable {
    case hello
    case helloOk = "hello_ok"
    case helloErr = "hello_err"
    case observe
    case observation
    case act
    case actResult = "act_result"
    case bringForward = "bring_forward"
    case bringForwardDone = "bring_forward_done"
    case bringBack = "bring_back"
    case bringBackDone = "bring_back_done"
    case arm
    case disarm
    case armResult = "arm_result"
    case stop
    case stopped
    case focusChanged = "focus_changed"
    case userActivity = "user_activity"
    case overlay
    case confirmShow = "confirm_show"
    case confirmReply = "confirm_reply"
    case listen
    case listenStatus = "listen_status"
    case transcript
    // ADR 0088 (v1.23): client audio for cloud speech
    case audioBegin = "audio_begin"
    case audioFrame = "audio_frame"
    case audioEnd = "audio_end"
    case heartbeat
    case taskCancel = "task_cancel"
    case taskCancelled = "task_cancelled"
    case apps
    case appsResult = "apps_result"
    // vision-core (v1.15)
    case screen
    case screenResult = "screen_result"
    case hitTest = "hit_test"
    case hitResult = "hit_result"
    case input
    case inputResult = "input_result"
    // live map (v1.24)
    case map
    case mapResult = "map_result"
}

/// A message body, one case per type.
public enum HCBody: Sendable, Equatable {
    case hello(HelloBody)
    case helloOk(HelloOkBody)
    case helloErr(HelloErrBody)
    case observe(ObserveBody)
    case observation(ObservationBody)
    case act(ActBody)
    case actResult(ActResultBody)
    case bringForward(BringForwardBody)
    case bringForwardDone(BringForwardDoneBody)
    case bringBack(BringBackBody)
    case bringBackDone(BringBackDoneBody)
    case arm(ArmBody)
    case disarm(DisarmBody)
    case armResult(ArmResultBody)
    case stop(StopBody)
    case stopped(StoppedBody)
    case focusChanged(FocusChangedBody)
    case userActivity(UserActivityBody)
    case overlay(OverlayBody)
    case confirmShow(ConfirmShowBody)
    case confirmReply(ConfirmReplyBody)
    case listen(ListenBody)
    case listenStatus(ListenStatusBody)
    case transcript(TranscriptBody)
    case audioBegin(AudioBeginBody)
    case audioFrame(AudioFrameBody)
    case audioEnd(AudioEndBody)
    case heartbeat(HeartbeatBody)
    case taskCancel(TaskCancelBody)
    case taskCancelled(TaskCancelledBody)
    case apps(AppsBody)
    case appsResult(AppsResultBody)
    case screen(ScreenBody)
    case screenResult(ScreenResultBody)
    case hitTest(HitTestBody)
    case hitResult(HitResultBody)
    case input(InputBody)
    case inputResult(InputResultBody)
    case map(MapBody)
    case mapResult(MapResultBody)

    public var type: HCMessageType {
        switch self {
        case .hello: .hello
        case .helloOk: .helloOk
        case .helloErr: .helloErr
        case .observe: .observe
        case .observation: .observation
        case .act: .act
        case .actResult: .actResult
        case .bringForward: .bringForward
        case .bringForwardDone: .bringForwardDone
        case .bringBack: .bringBack
        case .bringBackDone: .bringBackDone
        case .arm: .arm
        case .disarm: .disarm
        case .armResult: .armResult
        case .stop: .stop
        case .stopped: .stopped
        case .focusChanged: .focusChanged
        case .userActivity: .userActivity
        case .overlay: .overlay
        case .confirmShow: .confirmShow
        case .confirmReply: .confirmReply
        case .listen: .listen
        case .listenStatus: .listenStatus
        case .transcript: .transcript
        case .audioBegin: .audioBegin
        case .audioFrame: .audioFrame
        case .audioEnd: .audioEnd
        case .heartbeat: .heartbeat
        case .taskCancel: .taskCancel
        case .taskCancelled: .taskCancelled
        case .apps: .apps
        case .appsResult: .appsResult
        case .screen: .screen
        case .screenResult: .screenResult
        case .hitTest: .hitTest
        case .hitResult: .hitResult
        case .input: .input
        case .inputResult: .inputResult
        case .map: .map
        case .mapResult: .mapResult
        }
    }
}

extension HCMessageType {
    /// Wire directions (plan.md section 3, F136): who may ever send each type, every type; `heartbeat` is
    /// the only one in both. tests/contract/test_directions.py holds these equal to the brain's
    /// `hc/wire/directions.py` and to the plan table. Bridge's post-handshake filters drop `handshake`.
    public static let clientToBrain: Set<HCMessageType> = [
        .hello, .observation, .actResult, .bringForwardDone, .bringBackDone, .armResult, .stop, .focusChanged,
        .userActivity, .confirmReply, .listenStatus, .transcript, .heartbeat, .taskCancelled,
        .appsResult, .screenResult, .hitResult, .inputResult, .audioBegin, .audioFrame, .audioEnd, .mapResult,
    ]
    public static let brainToClient: Set<HCMessageType> = [
        .helloOk, .helloErr, .observe, .act, .bringForward, .bringBack, .arm, .disarm, .stopped, .overlay,
        .confirmShow, .listen, .heartbeat, .taskCancel, .apps, .screen, .hitTest, .input, .map,
    ]
    /// Sent only during the handshake; never after `hello_ok`.
    public static let handshake: Set<HCMessageType> = [.hello, .helloOk, .helloErr]
}
