"""The action-path registry's agent-id sites (F048 Rev 3 LOW c), split out of guardrails.action_paths for
size: (module, scope) sites that pass a non-literal agent id, each with a reason. `action_path_scan` flags
any other site."""

from guardrails.action_paths import (
    BRING,
    BRING_STEP,
    DISPATCHER,
    FOCUS,
    GUARD,
    HELLO,
    LIVE_CONFIRM,
    RUN_ONCE,
    SERVER,
    SESSION,
    UNDO_STEP,
)

# Rev 3 LOW c: (module, scope) sites that pass a non-literal agent id, each with a reason. Every value there
# is an agent the session already holds, propagated; none mints a new one.
AGENT_SITES: dict[tuple[str, str], str] = {
    (DISPATCHER, "_input_from_ticket"): "vision-core: the input's envelope agent is the ticket's (safety)",
    ("brain/hc/cu/calls.py", "Runner._gate_read"): "vision-core: a read-only step's Action takes the "
    "session's "
    "own agent",
    ("brain/hc/cu/calls.py", "Runner._post"): "vision-core: a step's Action takes the session's own agent",
    ("brain/hc/cu/calls.py", "Runner.submit_step"): "vision-core: the overlay label names the session's own "
    "agent",
    (
        "brain/hc/cu/files_run.py",
        "_step",
    ): "file-tools (ADR 0079): a `files` step's Action takes the session's own agent",
    ("brain/hc/cu/files_step.py", "build"): "file-tools (ADR 0079): the step's Action takes the agent its "
    "caller passed (the session's own)",
    (
        "brain/hc/cu/integration_run.py",
        "_step",
    ): "integrations (ADR 0085): an integration step's Action takes the session's own agent",
    (
        "brain/hc/cu/integration_step.py",
        "build",
    ): "integrations (ADR 0085): the step's Action takes the agent its caller passed (the session's own)",
    ("brain/hc/cu/calls.py", "Runner._log"): "vision-core: the step diagnostics line names the session's own "
    "agent; a log line never acts",
    ("brain/hc/cu/client.py", "CuClient.screen"): "vision-core: the read-only `screen` request carries the "
    "session's own agent (as build_observe)",
    ("brain/hc/cu/client.py", "CuClient.hit"): "vision-core: the read-only `hit_test` request carries the "
    "session's own agent",
    ("brain/hc/cu/client.py", "CuClient.map"): "v1.25: the read-only `map` request carries the session's own "
    "agent",
    ("brain/hc/cu/map_run.py", "_act"): "v1.25: a map action's Action takes the session's own agent",
    ("brain/hc/cu/vision_point.py", "_click"): "R3 (§ 10.7): the vision click's Action takes the session's "
    "own agent, like Runner._post",
    ("brain/hc/cu/reflex_target.py", "_ask"): "engine § 10.4: the fast-model pick request names the "
    "session's own agent; it only returns a listed id, the press then goes through the gate",
    ("brain/hc/cu/reflex.py", "attempt"): "engine § 10.4: the reflex's steps-log line names the session's "
    "own agent; a log line never acts",
    ("brain/hc/engine/pick.py", "ask"): "engine § 10.4: the pick's ProviderRequest takes the agent its "
    "caller passed (the session's own); a model request never acts",
    ("brain/hc/cu/map_view.py", "build"): "v1.25: the map action's Action takes the agent its caller passed "
    "(the session's own)",
    ("brain/hc/cu/gate_action.py", "build"): "vision-core: the step's Action takes the agent its caller "
    "passed "
    "(the session's own)",
    ("brain/hc/cu/loop.py", "CuTask.finish"): "vision-core: the task's cu_end diagnostics line names the "
    "session's own agent; a log line never acts",
    (BRING, "message_from_ticket"): "F053: the bring_forward's envelope agent is the ticket's (safety)",
    (BRING, "bring_back_message"): "F053: the bring_back names the hold's own agent (the bring_forward's)",
    (BRING, "overlay_message"): "F053: the overlay notice names the bring_forward's own agent",
    ("brain/hc/session/act_send.py", "ActSender._bring_record"): "F053: the `bring_forward` span field (the "
    "sent message's own agent); a span never acts",
    (BRING_STEP, "focus_action"): "F053: the focus-change Action takes the session's own agent",
    (BRING_STEP, "_answered"): "F053: the hold record keeps the action's own agent for its bring_back",
    (BRING_STEP, "rebring"): "F053 L5b: the re-bring's hold keeps the action's own agent for its bring_back",
    (FOCUS, "FocusState._report"): "F053: the `bring_back` span field (the hold's own agent)",
    (DISPATCHER, "_act_from_ticket"): "the act's envelope agent is the ticket's, bound by safety",
    ("brain/hc/act/journal.py", "UndoJournal.record"): "F062: the undo entry keeps the sent act's own "
    "envelope agent (entries are per agent); the journal never acts",
    ("brain/hc/act/observe.py", "build_observe"): "the observe envelope carries the requesting agent",
    ("brain/hc/session/sender.py", "Sender.build_apps"): "F191: the `apps` catalog request carries the "
    "task's own agent (as build_observe); a listing request never acts",
    ("brain/hc/session/task_apps.py", "for_session"): "F191: TaskApps takes the session's own agent",
    ("brain/hc/session/diagnose.py", "step"): "web-act: the step diagnostics line names the submitted "
    "action's own agent; a log line never acts",
    ("brain/hc/session/diagnose.py", "replan"): "web-act: the re-plan diagnostics line names the session's "
    "own agent; a log line never acts",
    ("brain/hc/session/diagnose.py", "end"): "web-act: the task-end diagnostics line names the session's own "
    "agent; a log line never acts",
    ("brain/hc/session/task_apps.py", "TaskApps._span"): "F191: the `apps` telemetry span field (the task's "
    "own agent); a span never acts",
    ("brain/hc/decide/check.py", "record_span"): "F092: a decision span field (all four checks)",
    ("brain/hc/decide/addressed.py", "addressed_question"): "F092: the addressed question names the agent "
    "it asks about (the caller's own AgentRef); a question never acts",
    ("brain/hc/decide/from_action.py", "action_facts"): "F092: the one helper copies the action's own agent "
    "into decision-question data; a question never acts",
    ("brain/hc/decide/from_action.py", "risk_question"): "F092: the risk question built from action_facts "
    "(the action's own agent)",
    ("brain/hc/decide/from_action.py", "grant_question"): "music-fixes: the grant.v1 question names the "
    "action's own agent; a question never acts",
    ("brain/hc/decide/from_action.py", "return_question"): "return-smart: the return.v1 question names the "
    "action's own agent; a question never acts",
    ("brain/hc/session/decisions_wiring.py", "request_factory"): "F092: the decisions provider request's "
    "agent, from the question (for spans), never an acting agent",
    ("brain/hc/lang/actions.py", "to_action"): "the Action takes the session's agent, passed in",
    ("brain/hc/providers/pool.py", "ClientPool._span"): "a telemetry span field",
    ("brain/hc/cli/session_cmd.py", "Tree._warm_pool"): "F102: the push-to-talk warm's `warm` telemetry span "
    "field (the tree's one agent); a warm never acts",
    ("brain/hc/cli/session_cmd.py", "Tree._span"): "F102: the ptt_start / ptt_relay telemetry span field; "
    "a span never acts",
    ("brain/hc/session/live_arm.py", "_span"): "F036: the `arm` telemetry span field (agt_session)",
    ("brain/hc/session/act_send.py", "ActSender._spans"): "F049: the `dispatch`/`app_response` telemetry "
    "span fields (the sent act's own agent); a span never acts",
    (LIVE_CONFIRM, "LiveConfirm.resolve"): "F183: the card request names the decided action's own agent "
    "(ConfirmRequest checks it equals the action's); the card never acts",
    (LIVE_CONFIRM, "LiveConfirm._span"): "F183: the `confirm` telemetry span field (the carded action's own "
    "agent); a span never acts",
    ("brain/hc/session/verify_step.py", "_record"): "F061: the outcome record keeps the settled action's own "
    "agent (its counters are per agent); a record never acts",
    ("brain/hc/session/step_check.py", "StepCheck.run"): "F179/F051: the `recheck` telemetry span field (the "
    "re-checked action's own agent); a span never acts",
    ("brain/hc/providers/run.py", "stream_turn"): "a telemetry span field",
    ("brain/hc/safety/labels.py", "granted"): "Labels carry the agent they were granted to",
    ("brain/hc/safety/tickets.py", "GateTicket.__init__"): "the agent of the gate-recorded decision",
    (HELLO, "hello_err"): "the fixed session agent of the hello reply",
    (HELLO, "hello_ok"): "the fixed session agent of the hello reply",
    ("brain/hc/session/observe_once.py", "<module>"): "OBSERVE_AGENT, the one agt_cli ref, and its labels",
    ("brain/hc/session/observe_once.py", "record_span"): "a telemetry span field",
    (RUN_ONCE, "_feed"): "the provider request's agent, for spans (F066: the feed is built here)",
    (RUN_ONCE, "_parse_span"): "F066: the `parse` telemetry span field (the session's own agent); a span "
    "never acts",
    (RUN_ONCE, "_turn"): "to_action with the session's own agent",
    (RUN_ONCE, "_reobserver"): "F179: the re-observe's requesting agent (the session's own), like _turn",
    ("brain/hc/act/undo.py", "plan"): "F063: the caller's agent, checked equal to the journal entry's own",
    ("brain/hc/session/retarget.py", "arrived"): "F193 D10: the `retarget` telemetry span field (the "
    "session's own agent); a span never acts",
    (UNDO_STEP, "_undo"): "F063: the undo's observe and Action use the session's own agent, like _turn",
    (SESSION, "<module>"): "CLI_RUN_PROFILE's labels for RUN_AGENT",
    (SESSION, "Session.on_input_started"): "a warm span field",
    ("brain/hc/session/run_cost.py", "record"): "a cost span field and its meter key (F116)",
    ("brain/hc/decide/model.py", "ModelDecider._open"): "F151: the decisions request's agent, copied into "
    "a DecisionCall cost record (counts only); a record never acts",
    ("brain/hc/session/decision_cost.py", "_book"): "F151: a decision_cost span field and its meter key",
    ("brain/hc/session/decision_cost.py", "flush"): "F151: the meter key of a too_many_pending unknown",
    ("brain/hc/session/asked_read.py", "AskedReader._ask"): "ADR 0081: the asked read's provider request "
    "takes the session's own agent (heard.hear passes session.agent.id); the reply only ever removes cards' "
    "asks, it never acts",
    ("brain/hc/audio/stt.py", "transcribe_utterance"): "F095: the caller's agent (agt_session for speech), "
    "passed into the STT request and its stt_request span; never minted here",
    ("bench/launchbench/rows_warm.py", "sample"): "F139: a warm span field in the launch bench",
    (SERVER, "_fallback_stop"): "F034: the fixed session agent of the stop the brain builds for a "
    "schema-invalid client `stop` line",
    ("brain/hc/session/router.py", "stopped_message"): "F034: the fixed session agent of the `stopped` reply",
    ("brain/hc/session/voice_support.py", "listen_message"): "F102: the fixed session agent of a push-to-talk"
    " `listen` (session-level; a listen never acts)",
    ("brain/hc/session/voice_support.py", "warm_pool"): "F102: the caller's agent, passed on as the `warm` "
    "telemetry span field (as Session.on_input_started); a warm never acts",
    ("brain/hc/session/arming.py", "ArmExchange.request"): "F136: the fixed session agent of `arm` "
    "(session-level; never an acting agent)",
    ("brain/hc/session/arming.py", "ArmExchange.disarm_message"): "F136: the fixed session agent of `disarm`",
    ("brain/hc/app/progress.py", "ProgressFeed._record"): "F180: the app-channel progress line copies the "
    "dispatcher record's own agent for display; builds no Action",
    ("brain/hc/app/progress.py", "ProgressFeed._paused"): "vision-p2 (ADR 0076): the paused line copies the "
    "yield record's own agent for display; builds no Action",
    ("brain/hc/cli/app_tasks.py", "AppTasks._send"): "F180: the app-channel result names the tree's one "
    "agent (RUN_AGENT) for display; builds no Action",
    ("brain/hc/cli/session_cmd.py", "_serve"): "F185: the tree's one agent (RUN_AGENT), passed to the "
    "hand-off for its `task_cancel` and its `replace` span; a cancel only stops and releases, never acts",
    ("brain/hc/session/task_handoff.py", "task_cancel_message"): "F185: the replaced task's own agent on its "
    "`task_cancel` (agent-scoped, no ticket: it only stops and releases that agent's input, never acts)",
    ("brain/hc/session/task_handoff.py", "_span"): "F185: the `replace` span field (the task's own agent)",
    ("brain/hc/server/liveness.py", "heartbeat"): "F033: the fixed session agent of the brain's own "
    "heartbeat (session-level, never an acting agent)",
    (
        "brain/hc/session/stop.py",
        "StopSwitch.record_spans",
    ): "F034: a telemetry span field (one stop span per registered session's own agent)",
    (SESSION, "Session.__init__"): "F034: CLI_RUN_PROFILE rebound to the session's own agent (same flags, "
    "never looser)",
    ("brain/hc/session/observe_once.py", "fetch_observation"): "F034: the observe request, its reply filter "
    "and its span carry the session's own agent, passed in by run_once (read-only)",
    ("brain/hc/agents/schema.py", "_id"): "a stored profile's own id, read from its file (F108); it names a "
    "profile and builds no Action. Nothing loads disk profiles into a run yet (F109/F123)",
    ("brain/hc/session/profile_labels.py", "labels_for"): "Labels bound to the agent passed in, which must "
    "already be the profile's (F108); propagates, never mints",
    ("brain/hc/providers/probe.py", "probe_latency"): "F089: the latency probe's fixed text-only "
    "ProviderRequest carries the caller's agent for its spans; builds no Action",
    ("brain/hc/providers/probe.py", "_spans"): "F089: a telemetry span field (probe_ttft, probe)",
    ("brain/hc/session/check_once.py", "_check"): "F089: hc check passes RUN_AGENT's id to the probe and "
    "warm spans; propagates, builds no Action",
    ("brain/hc/session/check_once.py", "_warm"): "F089: a warm span field",
    ("brain/hc/session/profile_labels.py", "session_labels"): "F188 L3: binds the run profile labels to the "
    "Session's own agent (the caller's AgentRef); labels never act",
    (GUARD, "order_guard"): "F188: the guard's synthetic Action, judged by a fresh stage, never submitted",
}
