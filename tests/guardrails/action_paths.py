"""The action-path registry (F048, spec S-1, plan.md § 9 and R6): every path that can produce an act.

Each path that exists today is listed in `PATHS`. Its runtime driver (`action_path_drivers.DRIVERS`) runs
it end to end with fakes, and the checker then asserts that each act it produces carries a gate decision
and a valid ticket. Paths that are planned but not built yet are listed in `FUTURE` (in `action_future`).
Their placeholders fail as soon as one of their reserved files appears, or their feature passes, while they
are still listed there. The AST scans (`action_path_scan`) fail on any module that produces an act, or
calls the dispatcher or a session entry, without a record here.

Modules are repo-relative paths; scopes are `Class.func`, `func`, `<class X>` or `<module>`. Exact names
only, never patterns. Adding a path:
- move its record from FUTURE (action_future.py) to PATHS;
- add a runtime driver;
- register its callers and Action sources.
"""

from dataclasses import dataclass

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
CU_CALLS = "brain/hc/cu/calls.py"  # vision-core: the computer-use step runner
UNDO_STEP, UNDO_CALLER = "brain/hc/session/undo_step.py", "brain/hc/session/undo_step.py:_undo"  # F063
VALIDATE_SITES: dict[tuple[str, str], str] = {
    (DISPATCHER, "_act_from_ticket"): "ActBody.model_validate of the ticket-bound body, strict",
    (BRING, "message_from_ticket"): "F053: BringForwardBody.model_validate of the ticket-bound body, strict",
    (DISPATCHER, "_input_from_ticket"): "vision-core: InputBody.model_validate of the ticket-bound body",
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
    # interact: a planner `put focus` is submitted again by focus_put.bind as a put to its adopted fresh focus
    ActionPath("planner", "F030", f"{SESSION}:Session.submit", "dispatch",
               frozenset({f"{RUN_ONCE}:_turn", "brain/hc/session/focus_put.py:bind"}), "", "planner"),
    ActionPath("confirm_yes", "F043", f"{SESSION}:Session.submit_confirmed", "dispatch_confirmed",
               frozenset({f"{LIVE_CONFIRM}:LiveConfirm.resolve"}), "", "confirm_yes"),  # F183: hc run --live
    ActionPath("confirm_now", "F044", f"{SESSION}:Session.submit_confirmed", "dispatch_confirmed",
               frozenset({f"{LIVE_CONFIRM}:LiveConfirm.resolve"}), "", "confirm_now"),  # F153: app pop-up
    ActionPath("bring_forward", "F053", f"{SESSION}:Session.submit", "dispatch",
               frozenset({f"{BRING_STEP}:step", f"{BRING_STEP}:rebring"}), "", "bring_forward"),
    ActionPath("undo", "F063", f"{SESSION}:Session.submit", "dispatch", frozenset({UNDO_CALLER}), "", "undo"),
    # vision-core (ADR 0073): each computer-use step (and each read-only member) through Session.submit(cu=)
    ActionPath("vision", "vision-core", f"{SESSION}:Session.submit", "dispatch",
               frozenset({f"{CU_CALLS}:Runner.submit_step", f"{CU_CALLS}:Runner._gate_read"}), "", "vision"),
)  # fmt: skip

# Where an Action may be built (`Action(`) or made from a parsed line (`to_action(`): "module:scope" -> names.
SOURCES: dict[str, frozenset[str]] = {
    "brain/hc/lang/actions.py:to_action": frozenset({"Action"}),  # planner: the runtime mints the ids
    f"{RUN_ONCE}:_turn": frozenset({"to_action"}),
    f"{BRING_STEP}:focus_action": frozenset({"Action"}),  # F053: the runtime-only bring_forward Action
    "brain/hc/act/undo.py:plan": frozenset({"Action"}),  # F063: the undo's `put … at range`
    "brain/hc/cu/gate_action.py:build": frozenset({"Action"}),  # vision-core: a step's Action, runtime ids
    "brain/hc/cu/files_step.py:build": frozenset({"Action"}),  # ADR 0079: a `files` step's Action
    "brain/hc/cu/integration_step.py:build": frozenset({"Action"}),  # ADR 0085: an integration step's Action
    "brain/hc/cu/map_view.py:build": frozenset({"Action"}),  # v1.25: a live map action's Action, runtime ids
    f"{CU_CALLS}:Runner._gate_read": frozenset({"Action"}),  # vision-core: a read-only member, gated too
}

# Per (module, name): definitions and type checks that are not a path (exemptions are per name, Rev 2 item 1).
DEFINERS: dict[str, frozenset[str]] = {
    DISPATCHER: frozenset(
        {
            "Act",
            "ActBody",
            "_act_from_ticket",
            "ConfirmedDecision",
            "BringForward",
            "Input",
            "InputBody",
            "_input_from_ticket",
        }
    ),
    BRING: frozenset({"BringForward", "BringForwardBody"}),  # F053: message_from_ticket, from a GateTicket
    "brain/hc/wire/codec.py": frozenset(
        {"Act", "ActBody", "BringForward", "BringForwardBody", "parse", "Message", "Input", "InputBody"}
    ),
    "brain/hc/wire/cu.py": frozenset({"InputBody"}),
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
GUARD = "brain/hc/safety/spend.py"
NOT_PATHS: dict[tuple[str, str, str], str] = {
    (GUARD, "order_guard", "Action"): "F188: one synthetic Action judged at import; never sent",
    (CONFIRM, "ConfirmQueue._confirm", "self.submit"): "ConfirmQueue.submit: the prompt queue's own intake "
    "of a ConfirmRequest, not Session.submit; it returns an answer, never an act (F179: `confirm` wraps it "
    "to mark the wait)",
    (SERVER, "_parse", "parse"): "codec.parse: the server's one read path for client lines (Rev 3 MEDIUM 1)",
    ("tools/engine_reflex_smoke.py", "Probe.map", "parse"): "codec.parse: the reflex smoke reads the local "
    "probe's map_result line; it never acts",
    ("tools/engine_controls_smoke.py", "look", "parse"): "codec.parse: the R3 controls smoke reads the local "
    "probe's map_result line; it never acts",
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
    (CU_CALLS, "Runner.run", "parse"): "vision-core: hc.cu.actions.parse, a tool_use block into a typed "
    "CuAction (bounds checks); not the codec, never an act",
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
    ("brain/hc/telemetry/steps_log.py", "StepsLog._write", "os.write"): "web-act: a step diagnostics line "
    "(ids and closed values only) to the run's steps file",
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
    ("brain/hc/cu/loop.py", "CuTask.turn", "io.send"): "vision-core: handed to CuClient, which sends only "
    "the "
    "read-only `screen` and `hit_test` it builds itself; an `input` goes only through cu.send from the "
    "dispatcher's outbox (BrainServer.send checks it)",
    ("brain/hc/session/task_apps.py", "TaskApps._request", "self._sender.send"): "F191: the Sender wrapper, "
    "which accepts only build_observe / build_apps outputs (hc.session.sender); never an act",
    ("tools/gen_protocol_corpus.py", "main", "fh.write"): "the generated corpus file under app/.build",
    ("tools/engine_reflex_smoke.py", "Probe.ask", "self.proc.stdin.write"): "reflex smoke: a map / act "
    "request line to the local hc-map-check probe it spawned (self-made targets only; never a brain session)",
    ("tools/live/hclive/cli.py", "cmd_run", "report.write"): "live harness: report.md/report.json into the "
    "local results folder; never the client socket",
    ("tools/live/hclive/cli.py", "main", "report.write"): "live harness: report.md/report.json into the "
    "local results folder; never the client socket",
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
    ("brain/hc/audio/cloud.py", "CloudSpeech._work", "stream.send"): "ADR 0088: client audio to the "
    "provider's speech stream (hc.providers.stt_stream); never the client socket",
    ("brain/hc/providers/stt_flux.py", "FluxStream.send", "self._socket.send"): "ADR 0088: audio to the "
    "Deepgram Flux WebSocket (fixed host, no redirects); never the client socket",
    ("brain/hc/providers/stt_flux.py", "FluxStream.end_turn", "self._socket.send"): "ADR 0088: Flux's "
    "ForceEndTurn control message; never the client socket",
    ("brain/hc/providers/stt_flux.py", "FluxStream.close", "self._socket.send"): "ADR 0088: Flux's "
    "CloseStream control message; never the client socket",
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
    (SESSION, "Session.retarget_to", "ctx"): "F193 D3.5: the task moved to a verified app; only "
    "`replace(self.ctx, allowed_apps=(app,), ui_language=None)` (the new app only, never grown; pinned by "
    "tests/guardrails/test_retarget_static.py)",
    ("brain/hc/session/cu_submit.py", "prepare", "ctx"): "vision-core: one computer-use step's context, "
    "under the agent's lock right before Session.submit's dispatch (only `replace(session.ctx, resolver=the "
    "step's CuView, allowed_apps=(the touched app,))`; mode, labels and the rest stay the session's)",
    ("brain/hc/session/heard.py", "_store", "ctx"): "ADR 0081: the user's own task words -> asked (only "
    "`replace(session.ctx, asked=facts(...))` from the task text and follow-ups; never model or screen text)",
    ("brain/hc/session/launch_catalog.py", "prepare", "ctx"): "F192 D8: the task's app catalog for a launch "
    "(only `replace(session.ctx, catalog=...)`; pinned by tests/guardrails/test_launch_static.py)",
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
    ("brain/hc/session/live_arm.py", "<module>", "agt_session"): "F036: the `arm` timing span's agent",
    (GUARD, "order_guard", "agt_guard"): "F188: the order guard's synthetic press, judged once at import",
}

# AGENT_SITES (Rev 3 LOW c, non-literal agent ids) lives in guardrails.action_agent_sites (file size).
# Calls whose `agent=` parameter is the session's own agent (F034 adds `Session(agent=...)`).
AGENT_CALLEES = frozenset({"Session", "build_session"})
