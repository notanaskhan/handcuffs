"""F061 test support: the armed Live rig with a fake decisions model, and readers for the outcome records and
the summary (docs/sprints/F061.md § 3)."""

from typing import Any

from hc.providers.base import ProviderRequest
from hc.providers.fake import FakeProvider, Step, Text
from hc.session.decisions_wiring import DecisionRoute
from hc.wire.observe import ObservationBody
from unit.session.run_support import element
from unit.session.step_support import LiveRun, live_rig

STALE = ("refused", "stale")
TAG = "[cli · Notes]"
FIELD = element("e2", "AXTextField", "Name", flags=("enabled", "focused", "editable"))


class Decisions(FakeProvider):
    """The decisions model: `step` answers step_done.v1; every risk.v1 question gets no_risk."""

    name = "fake"
    url_hash = None

    def __init__(self, step: Step | None = None) -> None:
        super().__init__([])
        self.step = step if step is not None else Text("done")
        self.requests: list[ProviderRequest] = []

    def stream(self, request: ProviderRequest) -> Any:
        self.requests.append(request)
        asked_step = "template: step_done.v1" in request.prompt
        return FakeProvider([self.step if asked_step else Text("no_risk")]).stream(request)

    def step_requests(self) -> list[ProviderRequest]:
        return [r for r in self.requests if "template: step_done.v1" in r.prompt]


def rig(results: list[tuple[str, str | None]], *, decider: Decisions | None = None, change: Any = None,
        rows: list[dict[str, Any]] | None = None, private: bool = False) -> LiveRun:  # fmt: skip
    route = None if decider is None else DecisionRoute(decider, "fake-decider")
    return live_rig(results=results, change=change, rows=rows, private=private, decisions=route)


def outcomes(run: LiveRun) -> list[dict[str, Any]]:
    return [r for r in run.records() if r.get("event") == "outcome"]


def summaries(run: LiveRun) -> list[str]:
    return [line for line in run.printed if not line.startswith("{") and " steps: " in line]


def summary_records(run: LiveRun) -> list[dict[str, Any]]:
    return [r for r in run.records() if r.get("event") == "summary"]


def step_spans(run: LiveRun) -> list[dict[str, Any]]:
    return [s for s in run.spans.rows if s.get("span") == "decision_step_done"]


def opaque(_i: int, body: ObservationBody) -> ObservationBody:
    return body.model_copy(update={"capability": "opaque"})


def picked(want: dict[int, bool], ref: str = "e8") -> Any:
    """Observe i shows `ref` selected or not, as `want[i]` says."""

    def change(i: int, body: ObservationBody) -> ObservationBody:
        if i not in want:
            return body
        rows = []
        for e in body.elements:
            flags = [f for f in e.flags if f != "selected"]
            flags += ["selected"] if e.ref == ref and want[i] else []
            rows.append(e.model_copy(update={"flags": flags}) if e.ref == ref else e)
        return body.model_copy(update={"elements": rows})

    return change


def kind(run: LiveRun) -> list[tuple[str, str | None, str, str]]:
    return [(r["kind"], r["cause"], r["effect"], r["judged"]) for r in outcomes(run)]
