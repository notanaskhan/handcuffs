"""The action-path registry (F048, spec S-1, plan.md § 9 and R6): every path that can produce an act.

Each path that exists today is listed in `PATHS`. Its runtime driver (`action_path_drivers.DRIVERS`) runs
it end to end with fakes, and the checker then asserts that each act it produces carries a gate decision
and a valid ticket. Paths that are planned but not built yet are listed in `FUTURE`. Their placeholders
fail as soon as one of their reserved files appears, or their feature passes, while they are still listed
there. The AST scans (`action_path_scan`) fail on any module that produces an act, or calls the dispatcher
or a session entry, without a record here.

Modules are repo-relative paths; scopes are `Class.func`, `func`, `<class X>` or `<module>`. Exact names
only, never patterns. Adding a path:
- move its record from FUTURE to PATHS;
- add a runtime driver;
- register its callers and Action sources.
"""

from dataclasses import dataclass
from pathlib import Path

ROOTS = ("brain/hc", "bench", "tools")  # the scanned trees
SESSION = "brain/hc/session/session.py"
DISPATCHER = "brain/hc/act/dispatcher.py"
RUN_ONCE = "brain/hc/session/run_once.py"
SERVER = "brain/hc/server/server.py"
HELLO = "brain/hc/server/hello.py"
GATE = "brain/hc/safety/gate.py"
SOCKET_READERS = frozenset({SERVER, "brain/hc/server/peer.py"})  # get_extra_info (Rev 4 item 1)
# Rev 4 item 2: wire validators called on a codec or wire name, allowed only here (and inside hc/wire).
BRING = "brain/hc/act/bring_forward.py"  # F053: the bring_forward / bring_back wire builders
BRING_STEP = "brain/hc/session/bring_forward.py"  # F053: the bring-forward step of hc run
FOCUS = "brain/hc/session/session_focus.py"  # F053: the hold and the turn end's bring_back
UNDO_STEP, UNDO_CALLER = "brain/hc/session/undo_step.py", "brain/hc/session/undo_step.py:_undo"  # F063
VALIDATE_SITES: dict[tuple[str, str], str] = {
    (DISPATCHER, "_act_from_ticket"): "ActBody.model_validate of the ticket-bound body, strict",
    (BRING, "message_from_ticket"): "F053: BringForwardBody.model_validate of the ticket-bound body, strict",
}
RESOLVER_LOAD = (SESSION, "Session.begin_turn")  # Rev 4 item 4
CONFIRM = "brain/hc/session/confirm.py"
LIVE_CONFIRM = "brain/hc/session/live_confirm.py"  # F183: the armed-Live card in hc run
FIX = "Fix: register it in tests/guardrails/action_paths.py (docs/sprints/F048.md)"


@dataclass(frozen=True)
class ActionPath:
    name: str
    feature: str
    entry: str  # "module:Class.method", the one function that hands an action to the dispatcher
    dispatcher_call: str  # "dispatch" or "dispatch_confirmed"
    callers: frozenset[str]  # "module:scope" production callers of `entry`
    wired_by: str  # when `callers` is empty: the feature that wires the path into production
    driver: str  # its key in action_path_drivers.DRIVERS

    @property
    def method(self) -> str:
        return self.entry.rsplit(".", 1)[1]


PATHS = (
    ActionPath("planner", "F030", f"{SESSION}:Session.submit", "dispatch",
               frozenset({f"{RUN_ONCE}:_turn"}), "", "planner"),
    ActionPath("confirm_yes", "F043", f"{SESSION}:Session.submit_confirmed", "dispatch_confirmed",
               frozenset({f"{LIVE_CONFIRM}:LiveConfirm.resolve"}), "", "confirm_yes"),  # F183: hc run --live
    ActionPath("confirm_now", "F044", f"{SESSION}:Session.submit_confirmed", "dispatch_confirmed",
               frozenset({f"{LIVE_CONFIRM}:LiveConfirm.resolve"}), "", "confirm_now"),  # F153: app pop-up
    ActionPath("bring_forward", "F053", f"{SESSION}:Session.submit", "dispatch",
               frozenset({f"{BRING_STEP}:step", f"{BRING_STEP}:rebring"}), "", "bring_forward"),
    ActionPath("undo", "F063", f"{SESSION}:Session.submit", "dispatch", frozenset({UNDO_CALLER}), "", "undo"),
)  # fmt: skip

# Where an Action may be built (`Action(`) or made from a parsed line (`to_action(`): "module:scope" -> names.
SOURCES: dict[str, frozenset[str]] = {
    "brain/hc/lang/actions.py:to_action": frozenset({"Action"}),  # planner: the runtime mints the ids
    f"{RUN_ONCE}:_turn": frozenset({"to_action"}),
    f"{BRING_STEP}:focus_action": frozenset({"Action"}),  # F053: the runtime-only bring_forward Action
    "brain/hc/act/undo.py:plan": frozenset({"Action"}),  # F063: the undo's `put … at range`
}

# Per (module, name): definitions and type checks that are not a path (exemptions are per name, Rev 2 item 1).
DEFINERS: dict[str, frozenset[str]] = {
    DISPATCHER: frozenset({"Act", "ActBody", "_act_from_ticket", "ConfirmedDecision", "BringForward"}),
    BRING: frozenset({"BringForward", "BringForwardBody"}),  # F053: message_from_ticket, from a GateTicket
    "brain/hc/wire/codec.py": frozenset(
        {"Act", "ActBody", "BringForward", "BringForwardBody", "parse", "Message"}
    ),
    "brain/hc/wire/act.py": frozenset({"ActBody"}),
    SESSION: frozenset({"Dispatcher", "ConfirmedDecision"}),
    "brain/hc/safety/tickets.py": frozenset({"ConfirmedDecision"}),
    "brain/hc/safety/ticket_registry.py": frozenset({"ConfirmedDecision"}),
    CONFIRM: frozenset({"ConfirmedDecision"}),
    LIVE_CONFIRM: frozenset({"ConfirmedDecision"}),  # F183: type checks of the queue's own result
    "brain/hc/core/action.py": frozenset({"Action"}),
}

# (module, scope, receiver chain) -> "<receiver kind>: <why it is not an act path>". The chain is the exact
# dotted expression (`self.submit`), so any other receiver in that scope still fails (Rev 3 LOW a). For
# example, a future `executor.submit` is "concurrent.futures executor: runs a callable, not an Action", and a
# singledispatch `.dispatch` is "functools.singledispatch: a type-dispatched function, not the Dispatcher".
NOT_PATHS: dict[tuple[str, str, str], str] = {
    (CONFIRM, "ConfirmQueue._confirm", "self.submit"): "ConfirmQueue.submit: the prompt queue's own intake "
    "of a ConfirmRequest, not Session.submit; it returns an answer, never an act (F179: `confirm` wraps it "
    "to mark the wait)",
    (SERVER, "_parse", "parse"): "codec.parse: the server's one read path for client lines (Rev 3 MEDIUM 1)",
    (HELLO, "check_hello", "parse"): "codec.parse: the hello handshake's read of the first client line",
    ("brain/hc/session/observe_once.py", "<module>", "Message"): "the `Send` type alias for a wire sender",
    ("brain/hc/session/router.py", "<module>", "Message"): "F034: the Router's `Send` type alias (it only "
    "ever sends `stopped`, built by stopped_message)",
    ("brain/hc/session/arming.py", "<module>", "Message"): "F136: ArmExchange's `Send` type alias (it only "
    "ever sends `arm` and `disarm`, which it builds itself; never an act)",
    (
        "brain/hc/session/live_arm.py",
        "<module>",
        "Message",
    ): "F036: the Live arm site's `Send` type alias; it hands the send "
    "only to ArmExchange (arm/disarm), never an act",
    (
        "brain/hc/lang/parser.py",
        "_one_string",
        "parse",
    ): "the line grammar's own parser closure, not the codec",
    ("brain/hc/session/act_send.py", "<module>", "Message"): "F049: ActSender's `Send` type alias; it sends "
    "only the dispatcher's own `ready` act (from the outbox, which BrainServer.send checks)",
    ("bench/launchbench/rows_stop.py", "stop_message", "parse"): "codec.parse: F139 builds the protocol "
    "fixture's client `stop` message for the stop row; it parses a stop, never makes an act",
}

# Rev 3 MEDIUM 1: the only scopes that write to or drain a client writer.
WRITERS = frozenset({(SERVER, "BrainServer.send"), (SERVER, "BrainServer._reply"), (SERVER, "_shut")})
# (module, scope, receiver chain) -> why a `.write(` there is not a client frame.
WRITE_SITES: dict[tuple[str, str, str], str] = {
    ("brain/hc/cli/link.py", "emit", "cfg.stdout.write"): "the CLI's own stdout",
    ("brain/hc/cli/link.py", "emit", "cfg.stderr.write"): "the CLI's own stderr",
    ("brain/hc/cli/run_cmd.py", "_line", "stream.write"): "a printed event line to stdout (through the "
    "run's OutputHold, F183)",
    ("brain/hc/cli/__init__.py", "_write_crash", "sys.stderr.write"): "a scrubbed crash line to stderr",
    ("brain/hc/cli/spawn.py", "start_client", "os.write"): "the one-time session token to the child's pipe",
    ("brain/hc/cli/app_io.py", "AppIO._flush", "os.write"): "F101: an app-channel `state`/`ended` line "
    "(F180: or a `progress`/`result` line, hc.app.task_messages) to the menu-bar app's inherited fd, never "
    "the client socket",
    ("brain/hc/cli/session_cmd.py", "_line", "stream.write"): "F101: a fixed line to the session's stderr",
    ("brain/hc/cli/session_cmd.py", "_end", "tree.io.drain"): "F101: AppIO.drain, flushing the app channel's "
    "last `ended` line; not a client writer",
    ("brain/hc/telemetry/timing.py", "TimingLog.span", "os.write"): "a timing line to the run's timing file",
    (
        "brain/hc/session/confirm_terminal.py",
        "TerminalPrompter.notice",
        "os.write",
    ): "a confirmation card to the tty",
    (
        "brain/hc/session/confirm_terminal.py",
        "TerminalPrompter._write",
        "os.write",
    ): "a confirmation card to the tty",
    ("brain/hc/cli/link.py", "Link._run", "handle.send"): "SessionHandle.send, which is BrainServer.send, "
    "handed to the observe body",
    ("brain/hc/providers/pool.py", "ClientPool._head", "client.send"): "the httpx client's warm HEAD to the "
    "model provider, not the client socket",
    (SERVER, "BrainServer._accept", "self.send"): "BrainServer.send itself, bound into the SessionHandle",
    ("brain/hc/session/observe_once.py", "fetch_observation", "sender.send"): "the Sender wrapper, which "
    "accepts only build_observe outputs (F030 rev 2 item 6)",
    (RUN_ONCE, "_turn", "io.send"): "the turn's send, wrapped by session.sender (observe only)",
    ("brain/hc/cli/app_turn.py", "real_turn", "env.send"): "F185: the tree's send, handed to run_one "
    "(the F180 task body, moved from AppTasks.run); the turn wraps it in session.sender (observe only)",
    (RUN_ONCE, "_reobserver", "io.send"): "F179: the wait barrier's re-observe, wrapped by session.sender "
    "(observe only, build_observe)",
    (UNDO_STEP, "_undo", "io.send"): "F063: the undo's observe, wrapped by session.sender (observe only)",
    ("tools/gen_protocol_corpus.py", "main", "fh.write"): "the generated corpus file under app/.build",
    ("brain/hc/cli/hygiene/cli.py", "_say", "stream.write"): "F174: `make hygiene` report lines to its "
    "own stdout/stderr (masked, never a value); a dev tool, never the client socket",
    ("brain/hc/cli/hygiene/gitproc.py", "CatFile.read_many", "stdin.write"): "F174: object ids to the "
    "`git cat-file` child's stdin pipe; never the client socket",
    ("bench/launchbench/rows_stop.py", "one", "link.send"): "F139: FakeLink.send, the bench's in-memory test "
    "link (records messages, answers observe); never a socket. The turn's send, so the Sender wrapper "
    "applies",
    ("brain/hc/core/owned_file.py", "_write_temp", "os.write"): "an agent profile's 0600 temp file (F108), "
    "renamed into the agents folder; a local file, never the client socket",
    ("brain/hc/providers/metadata.py", "_fetch", "client.send"): "F089: the pool-issued httpx client's "
    "model-info GET/POST to the job's own provider host (no redirects); never the client socket",
    ("brain/hc/providers/stt_openai.py", "OpenAISttProvider._send", "client.send"): "F095: the pool-issued "
    "httpx client's transcription POST to the [stt] route's own host (no redirects); never the client socket",
    ("brain/hc/cli/link.py", "Link._on_session", "self.cfg.stderr.write"): "F049 W1: the fixed refusal "
    "line for a test-build client, to the CLI's stderr",
    ("brain/hc/cli/live_phrase.py", "ask", "io.stderr.write"): "F036: the --live phrase prompt to the "
    "terminal's stderr",
    ("brain/hc/cli/link.py", "Link._cleanup", "self.arming.drain"): "F036: ArmExchange.drain awaits its own "
    "bounded disarm tasks; not a stream drain",
    (
        "brain/hc/session/live_arm.py",
        "_arm",
        "run.send",
    ): "F036: the session's send handed to ArmExchange.request / .disarm, which send only `arm` and `disarm`",
    (
        "brain/hc/session/live_arm.py",
        "LiveRun._on_stop",
        "self.send",
    ): "F036: handed to ArmExchange.disarm (a `disarm` only)",
    (
        "brain/hc/session/live_arm.py",
        "LiveRun.finish",
        "self.send",
    ): "F036: handed to ArmExchange.disarm (a `disarm` only)",
}

# Rev 3 MEDIUM 2: what the gate is fed. Stores to these attributes only in Session.__init__; no stores to
# class attributes of these classes; setattr only on `self` (or a listed site).
FED = frozenset({"gate", "ctx", "decide"})
# F036: (module, scope, attribute) stores of a FED attribute outside Session.__init__, each with a reason. The
# exact statement is pinned by tests/guardrails/live_path.py (Mode.LIVE is produced only there).
FED_STORE_SITES: dict[tuple[str, str, str], str] = {
    (SESSION, "Session.begin_turn", "ctx"): "F036: the one producer of Mode.LIVE, from the run's LiveState "
    "at turn start (only `replace(self.ctx, mode=Mode.LIVE)`; labels and everything else unchanged)",
    (SESSION, "Session._turn_language", "ctx"): "F179 (b): the turn's ui_language from the observation "
    "(only `replace(self.ctx, ui_language=...)`; pinned by tests/guardrails/live_path.py language_store)",
}
GUARDED_CLASSES = frozenset({"Gate", "GateContext", "Dispatcher", "Session", "TicketIssuer"})
SETATTR_SITES: dict[tuple[str, str, str], str] = {
    (SERVER, "_raise_limit", "reader"): "StreamReader's line limit has no public setter (stdlib, 3.8-3.14)",
    ("brain/hc/providers/vision.py", "_make", "verdict"): "F089: ImageSupport is read-only (its __setattr__ "
    "raises), so its one factory fills the new object with object.__setattr__; not a gate input",
}

# Private dispatch attributes and their one owning class (Rev 2 item 1).
PRIVATE: dict[str, tuple[str, str]] = {
    "_ready": (DISPATCHER, "Dispatcher"),
    "_live_ready": (DISPATCHER, "Dispatcher"),
    "_armed": (DISPATCHER, "Dispatcher"),
    "_tickets": (DISPATCHER, "Dispatcher"),
    "_dispatcher": (SESSION, "Session"),
    "_gate": (DISPATCHER, "Dispatcher"),
    "_stages": (GATE, "Gate"),  # Rev 4 item 3: gutting the gate
    "_timeout_s": (GATE, "Gate"),
    "_clock": (GATE, "Gate"),
}
# Private names other classes also define for themselves: `self.<name>` in any class is its own attribute.
SELF_OK = frozenset({"_clock"})
# (module, scope, attribute) -> why a same-named attribute of another class is not the dispatcher's.
PRIVATE_ALIASES: dict[tuple[str, str, str], str] = {
    ("brain/hc/safety/tickets.py", "TicketIssuer.issue", "_ready"): "TicketKeys._ready: whether the "
    "session key exists, not Dispatcher._ready",
}
NO_SUBCLASS = frozenset({"Dispatcher", "Session"})

# multi_agent (Rev 2 item 4): the one acting agent is agt_cli. Other agent id literals need a reason here.
AGENT = "agt_cli"
AGENT_ID_EXCEPTIONS: dict[tuple[str, str, str], str] = {
    (SESSION, "Session._lock", "agt_unknown"): "the lock key for a non-Action input, which the dispatcher "
    "denies as bad input; never an acting agent",
    ("bench/launchbench/rows_warm.py", "<module>", "agt_bench"): "the F139 bench's warm-up span agent (F090 "
    "rows); it builds no Action",
    (
        "brain/hc/session/live_arm.py",
        "<module>",
        "agt_session",
    ): "F036: the session-level agent of the `arm` timing span; it builds no Action",
}

# Rev 3 LOW c: (module, scope) sites that pass a non-literal agent id, each with a reason. Every value there
# is an agent the session already holds, propagated; none mints a new one.
AGENT_SITES: dict[tuple[str, str], str] = {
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
    ("brain/hc/decide/check.py", "record_span"): "F092: a decision span field (all four checks)",
    ("brain/hc/decide/addressed.py", "addressed_question"): "F092: the addressed question names the agent "
    "it asks about (the caller's own AgentRef); a question never acts",
    ("brain/hc/decide/from_action.py", "action_facts"): "F092: the one helper copies the action's own agent "
    "into decision-question data; a question never acts",
    ("brain/hc/decide/from_action.py", "risk_question"): "F092: the risk question built from action_facts "
    "(the action's own agent)",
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
    (UNDO_STEP, "_undo"): "F063: the undo's observe and Action use the session's own agent, like _turn",
    (SESSION, "<module>"): "CLI_RUN_PROFILE's labels for RUN_AGENT",
    (SESSION, "Session.on_input_started"): "a warm span field",
    ("brain/hc/session/run_cost.py", "record"): "a cost span field and its meter key (F116)",
    ("brain/hc/decide/model.py", "ModelDecider._open"): "F151: the decisions request's agent, copied into "
    "a DecisionCall cost record (counts only); a record never acts",
    ("brain/hc/session/decision_cost.py", "_book"): "F151: a decision_cost span field and its meter key",
    ("brain/hc/session/decision_cost.py", "flush"): "F151: the meter key of a too_many_pending unknown",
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
}
# Calls whose `agent=` parameter is the session's own agent (F034 adds `Session(agent=...)`).
AGENT_CALLEES = frozenset({"Session", "build_session"})


@dataclass(frozen=True)
class FuturePath:
    name: str
    feature: str | None  # None: no feature yet (proposed in docs/sprints/F048.md)
    reserved: tuple[str, ...]  # repo-relative files where plan.md puts the path
    what: str


FUTURE = (
    FuturePath("instant", "F091", ("brain/hc/instant/__init__.py", "brain/hc/instant/matcher.py"),
               "local matcher -> Action -> same gate (plan.md 5.5)"),
    FuturePath("harness", "F099", ("bench/harness.py",), "the benchmark harness driving sessions"),
    FuturePath("mcp", "F133", ("brain/hc/server/mcp.py", "brain/hc/mcp/__init__.py"),
               "MCP tool calls, each through the gate with its own agent id"),
    FuturePath("replay", None, ("brain/hc/session/replay.py",), "replaying recorded actions"),
    FuturePath("multi_agent", "F123", ("brain/hc/session/coordinator.py",),
               "a second agent acting (also: any agent id other than agt_cli, scanned)"),
)  # fmt: skip


def future_violations(repo: Path, features: list[dict[str, object]]) -> list[str]:
    """A FUTURE path that appeared (a reserved file exists) or whose feature passes while still listed."""
    passing = {f.get("id") for f in features if f.get("passes") is True}
    found: list[str] = []
    for path in FUTURE:
        fix = (f"Fix: move `{path.name}` from FUTURE to PATHS in tests/guardrails/action_paths.py and add a "
               "runtime driver (docs/sprints/F048.md)")  # fmt: skip
        for rel in path.reserved:
            if (repo / rel).exists():
                found.append(f"{rel}: the {path.name} path ({path.feature or 'no feature'}) appeared. {fix}")
        if path.feature is not None and path.feature in passing:
            found.append(
                f"docs/features.json: {path.feature} passes but `{path.name}` is still FUTURE. {fix}"
            )
    return found
