"""F191 e2e fakes: a FakeChild whose hello lists `apps` / `apps_result` and that answers every `apps` with five
canary apps (one name with a newline, one with U+202E), plus a planner spy that keeps every request it got.
Nothing real is listed."""

from typing import Any

from e2e.support import HELLO_BODY, FakeChild, FakeSpawner, observation_for
from hc.providers.fake import FakeProvider

CANARY = "CANARY-APP"
CANARY_ID = "dev.canary"
NAMES = ["CANARY-APP-1", "CANARY-APP-2\nnext", "CANARY-APP-3‮evil", "CANARY-APP-4", "CANARY-APP-5"]
IDS = ["dev.canary.one", "dev.canary.two", "dev.canary.three", "dev.canary.four", "dev.canary.five"]
TYPES = (*HELLO_BODY["types"], "apps", "apps_result")


def canary_answer(request: dict[str, Any]) -> dict[str, Any]:
    apps = [{"bundle_id": i, "installed": True, "name": n, "pids": [500 + k] if k % 2 else []}
            for k, (i, n) in enumerate(zip(IDS, NAMES, strict=True))]  # fmt: skip
    return {"agent": request["agent"], "id": "msg_0061appsresult", "ts_ns": 1, "type": "apps_result", "v": 1,
            "body": {"apps": apps, "reason": None, "reply_to": request["id"], "status": "listed",
                     "truncated": False}}  # fmt: skip


async def cataloguing(child: FakeChild) -> int | None:
    """Lists apps_result in its hello; answers `apps` with the canaries and `observe` with the Notes fixture."""
    child.types = TYPES
    conn = await child.connect()
    while True:
        message = await conn.recv(timeout=120)
        child.requests.append(message)
        if message["type"] == "apps":
            await conn.send(canary_answer(message))
        elif message["type"] == "observe":
            await conn.send(observation_for(message, "observation"))


def spawner() -> FakeSpawner:
    return FakeSpawner(cataloguing)


class Spy(FakeProvider):
    """A FakeProvider that keeps every request (planner or decisions) it was asked to stream."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.requests: list[Any] = []

    def stream(self, request: Any) -> Any:
        self.requests.append(request)
        return super().stream(request)

    def bodies(self) -> str:
        return "\n".join(f"{r.system}\n{r.prompt}" for r in self.requests)
