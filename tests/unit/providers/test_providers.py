"""F016: provider interface, stream_turn and FakeProvider (docs/sprints/F016.md, rev 2)."""

import asyncio
import datetime
import json
import math
import traceback
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.core.ids import AgentId, TurnId
from hc.core.refs import AppRef
from hc.providers.base import Chunk, ProviderError, ProviderRequest, ProviderTimeout
from hc.providers.fake import Duplicate, Fail, FakeProvider, Malformed, Stall, Text
from hc.providers.run import stream_turn
from hc.providers.scrub import scrub
from hc.telemetry.timing import TimingLog

APP = AppRef(bundle_id="com.apple.Notes", pid=1, name="Notes")


def request(**kw: Any) -> ProviderRequest:
    ids: dict[str, Any] = {"agent": AgentId("agt_1"), "turn": TurnId("trn_1"), "app": APP}
    base = {**ids, "model": "fake-model", "system": "sys", "prompt": "do it", "max_output_tokens": 100}
    return ProviderRequest(**{**base, **kw})


class Env:
    def __init__(self, tmp: Path) -> None:
        self.clock = FakeClock(date=datetime.date(2026, 12, 16))
        self.log = TimingLog(tmp / "logs", self.clock)
        self.path = tmp / "logs" / "timing-20261216.jsonl"

    async def sleep(self, seconds: float) -> None:
        self.clock.advance(int(seconds * 1e9))
        await asyncio.sleep(0)

    def spans(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines()]

    def run(self, provider: Any, **kw: Any) -> AsyncGenerator[Chunk]:
        args: dict[str, Any] = {"timing": self.log, "clock": self.clock, "first_chunk_timeout_s": 0.05,
                                "idle_timeout_s": 0.05, **kw}  # fmt: skip
        return stream_turn(provider, request(), **args)


async def collect(gen: AsyncGenerator[Chunk]) -> list[Chunk]:
    return [c async for c in gen]


def test_chunks_in_order_with_ttft_and_inference_spans(tmp_path: Path) -> None:
    env = Env(tmp_path)
    fake = FakeProvider(
        [Text("tap e1\n", 0.2), Text("tap e2\n", 0.1), Text('done "ok"\n', 0.1)], sleep=env.sleep
    )
    chunks = asyncio.run(collect(env.run(fake)))
    assert [(c.seq, c.text) for c in chunks] == [(0, "tap e1\n"), (1, "tap e2\n"), (2, 'done "ok"\n')]
    spans = env.spans()
    assert [s["span"] for s in spans] == ["ttft", "inference"]
    assert spans[0]["ms"] == 200.0 and math.isclose(spans[1]["ms"], 400.0)
    assert spans[1]["outcome"] == "ok" and all(
        s["provider"] == "fake" and s["app"] == "com.apple.Notes" for s in spans
    )


def test_duplicates_and_malformed_lines_pass_through(tmp_path: Path) -> None:
    env = Env(tmp_path)
    fake = FakeProvider([Text("tap e1\n"), Duplicate(0), Malformed("click e1\n")], sleep=env.sleep)
    chunks = asyncio.run(collect(env.run(fake)))
    assert [(c.seq, c.text) for c in chunks] == [(0, "tap e1\n"), (0, "tap e1\n"), (1, "click e1\n")]


def test_duplicate_of_an_unsent_chunk_is_rejected() -> None:
    with pytest.raises(ValueError):
        FakeProvider([Duplicate(0), Text("x")])


def test_cancel_task_after_first_chunk_closes_with_zero_extra_pulls(tmp_path: Path) -> None:
    env = Env(tmp_path)
    fake = FakeProvider([Text("a\n"), Text("b\n", 0.5), Text("c\n")], sleep=env.sleep)

    async def main() -> None:
        got: list[Chunk] = []

        async def consume() -> None:
            async for c in env.run(fake):
                got.append(c)
                await asyncio.Event().wait()  # hold after the first chunk

        task = asyncio.create_task(consume())
        await asyncio.sleep(0.01)
        pulls = fake.pulls
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0)
        assert fake.closed and fake.pulls == pulls == 1 and len(got) == 1

    asyncio.run(main())
    assert env.spans()[-1]["outcome"] == "cancelled"


def test_aclose_closes_the_provider(tmp_path: Path) -> None:
    env = Env(tmp_path)
    fake = FakeProvider([Text("a\n"), Text("b\n")], sleep=env.sleep)

    async def main() -> None:
        gen = env.run(fake)
        assert (await anext(gen)).text == "a\n"
        await gen.aclose()
        await asyncio.sleep(0)
        assert fake.closed and fake.pulls == 1

    asyncio.run(main())
    assert env.spans()[-1]["outcome"] == "cancelled"


def test_cancel_while_waiting_for_the_first_chunk(tmp_path: Path) -> None:
    env = Env(tmp_path)
    fake = FakeProvider([Stall()], sleep=env.sleep)

    async def main() -> None:
        task = asyncio.create_task(collect(env.run(fake, first_chunk_timeout_s=5, idle_timeout_s=5)))
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert fake.closed

    asyncio.run(main())
    assert [(s["span"], s.get("outcome")) for s in env.spans()] == [("inference", "cancelled")]


def test_no_first_chunk_times_out_without_a_ttft_span(tmp_path: Path) -> None:
    env = Env(tmp_path)
    with pytest.raises(ProviderTimeout):
        asyncio.run(collect(env.run(FakeProvider([Stall()]))))
    assert [(s["span"], s.get("outcome")) for s in env.spans()] == [("inference", "timeout")]


def test_stall_after_one_chunk_times_out(tmp_path: Path) -> None:
    env = Env(tmp_path)
    got: list[Chunk] = []

    async def main() -> None:
        async for c in env.run(FakeProvider([Text("a\n"), Stall()])):
            got.append(c)

    with pytest.raises(ProviderTimeout):
        asyncio.run(main())
    assert len(got) == 1 and [s["span"] for s in env.spans()] == ["ttft", "inference"]
    assert env.spans()[-1]["outcome"] == "timeout"


LEAKS = ("zq1leak", "zq2leak", "zq3leak", "zq4leak", "zq5leak")
SECRET = "boom sk-ant-api03-{} AIza{} Bearer {} x-api-key: {} https://u:{}@h.io/x".format(*LEAKS)


def test_fail_after_two_chunks_then_a_scrubbed_error_without_chaining(tmp_path: Path) -> None:
    env = Env(tmp_path)
    got: list[Chunk] = []

    async def main() -> None:
        async for c in env.run(FakeProvider([Text("a\n"), Text("b\n"), Fail(SECRET)])):
            got.append(c)

    with pytest.raises(ProviderError) as info:
        asyncio.run(main())
    assert len(got) == 2
    rendered = "".join(traceback.format_exception(info.value))
    assert not any(leak in rendered for leak in LEAKS)
    assert info.value.__cause__ is None and info.value.__context__ is None
    assert env.spans()[-1]["outcome"] == "error" and not any(leak in env.path.read_text() for leak in LEAKS)


class Raw:
    name = "fake"

    def __init__(self, item: Any = None, exc: BaseException | None = None) -> None:
        self.item, self.exc = item, exc

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Any]:
        if self.exc is not None:
            raise self.exc
        yield self.item


@pytest.mark.parametrize("exc", [RuntimeError(SECRET), ProviderError(SECRET), ProviderTimeout(SECRET)])
def test_every_error_is_scrubbed_and_keeps_its_kind(tmp_path: Path, exc: BaseException) -> None:
    env = Env(tmp_path)
    with pytest.raises(ProviderError) as info:
        asyncio.run(collect(env.run(Raw(exc=exc))))
    assert not any(leak in str(info.value) for leak in LEAKS)
    assert isinstance(info.value, ProviderTimeout) == isinstance(exc, ProviderTimeout)


@pytest.mark.parametrize("item", ["tap e1", Chunk(-1, "x"), Chunk(True, "x"), Chunk(0, b"x"), None])  # type: ignore[arg-type]
def test_invalid_chunks_end_the_stream(tmp_path: Path, item: Any) -> None:
    with pytest.raises(ProviderError):
        asyncio.run(collect(Env(tmp_path).run(Raw(item))))


@pytest.mark.parametrize(
    "text",
    ["key sk-proj-AbCd1234", "AIzaSyD12345678", "Bearer abc.def.ghi", "x-api-key: zzz", "https://user:pw@api.x/v1",
     "tok " + "a" * 40],
)  # fmt: skip
def test_scrub_each_secret_shape(text: str) -> None:
    out = scrub(text)
    assert "[redacted]" in out
    assert not any(s in out for s in ("AbCd1234", "SyD1234", "abc.def", "zzz", "user:pw", "a" * 40))


def test_scrub_controls_and_cap_after_scrubbing() -> None:
    assert "\x1b" not in scrub("a\x1b[2Jb\nc")
    long = scrub("sk-" + "x" * 50 + " " + "word " * 100)
    assert len(long) == 200 and long.startswith("[redacted]") and long.endswith("\u2026")


@pytest.mark.parametrize(
    "kw",
    [{"model": ""}, {"model": "https://u:p@x"}, {"model": "sk-ant-x"}, {"max_output_tokens": 0},
     {"max_output_tokens": True}, {"agent": "agt_1"}, {"app": "com.apple.Notes"}],
)  # fmt: skip
def test_request_validation(kw: dict[str, Any]) -> None:
    with pytest.raises((TypeError, ValueError)):
        request(**kw)


@pytest.mark.parametrize("kw", [{"first_chunk_timeout_s": 0}, {"idle_timeout_s": float("inf")},
                                {"idle_timeout_s": -1}, {"first_chunk_timeout_s": True}])  # fmt: skip
def test_timeouts_validated_before_streaming(tmp_path: Path, kw: dict[str, Any]) -> None:
    with pytest.raises((TypeError, ValueError)):
        asyncio.run(collect(Env(tmp_path).run(FakeProvider([Text("a")]), **kw)))


def test_unknown_provider_name_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        asyncio.run(collect(Env(tmp_path).run(FakeProvider([Text("a")], name="evil.example"))))


@pytest.mark.timing
def test_scrub_is_linear_on_huge_input() -> None:
    import time

    for body in ("a." * 500_000, ("x" * 31 + ".") * 32_000, "https://" * 100_000):
        t = time.perf_counter()
        scrub(body)
        assert time.perf_counter() - t < 0.25


@pytest.mark.parametrize(
    "text",
    ["api_key=abc123SHORTkey", "token=hunter2", "password=p@ss", "https://u:pa/ss@host",
     "sk" + chr(0x200B) + "-ant-zq1leak", "sk-" + chr(0) + "ant-api03-zq1leak", "Bearer" + chr(0) + "zq1leak",
     '{"x-api-key": "zq1leak"}', "Authorization: Basic zq1leak", "x-goog-api-key: zq1leak", "xoxb-1-zq1leak",
     "ghp_zq1leak", "sk_live_zq1leak", '"api_key": "zq1leak"', "key=zq1leak",
     "Bearer" + chr(0x200B) + "zq1leak", "\uff53\uff4b-zq1leak",
     "refresh_token=zq1leak", "client_secret=zq1leak", "auth_token: zq1leak", "sk" + chr(0) + "-ant-zq1leak"],
)  # fmt: skip
def test_scrub_more_shapes(text: str) -> None:
    out = scrub(text)
    assert not any(s in out for s in ("SHORTkey", "hunter2", "p@ss", "pa/ss", "zq1leak")), out


def test_a_token_cut_at_the_scan_limit_is_dropped() -> None:
    out = scrub("x " * 2040 + "zq1leak" + "q" * 40)
    assert "zq1leak" not in out


class HTTPErr(ProviderError):
    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"HTTP {status}: {body}")


class BadStr(Exception):
    def __str__(self) -> str:
        raise RuntimeError("nope")


@pytest.mark.parametrize("exc", [HTTPErr(401, SECRET), BadStr()])
def test_odd_exceptions_still_become_scrubbed_provider_errors(tmp_path: Path, exc: BaseException) -> None:
    with pytest.raises(ProviderError) as info:
        asyncio.run(collect(Env(tmp_path).run(Raw(exc=exc))))
    assert type(info.value) is ProviderError and info.value.__context__ is None
    assert not any(leak in "".join(traceback.format_exception(info.value)) for leak in LEAKS)


@pytest.mark.parametrize("extra", [[], [ValueError(SECRET)]])
def test_cancellation_inside_an_exception_group_comes_out_bare(
    tmp_path: Path, extra: list[Exception]
) -> None:
    group = BaseExceptionGroup("g", [asyncio.CancelledError(), *extra])
    with pytest.raises(asyncio.CancelledError) as info:
        asyncio.run(collect(Env(tmp_path).run(Raw(exc=group))))
    assert info.value.__context__ is None
    assert not any(leak in "".join(traceback.format_exception(info.value)) for leak in LEAKS)


class Stubborn:
    """Swallows cancellation and yields late."""

    name = "fake"

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        try:
            try:
                await asyncio.sleep(0.3)
            except asyncio.CancelledError:
                await asyncio.sleep(0.15)
            yield Chunk(0, "late\n")
        finally:
            pass


def test_a_provider_swallowing_the_timeout_still_times_out(tmp_path: Path) -> None:
    env = Env(tmp_path)
    with pytest.raises(ProviderTimeout):
        asyncio.run(collect(env.run(Stubborn())))
    assert env.spans()[-1]["outcome"] == "timeout"


class SlowClose:
    name = "fake"

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        try:
            yield Chunk(0, "a\n")
            yield Chunk(1, "b\n")
        finally:
            await asyncio.sleep(2.0)


@pytest.mark.timing
def test_a_slow_close_cannot_hold_cancellation(tmp_path: Path) -> None:
    import time

    env = Env(tmp_path)

    async def main() -> float:
        gen = env.run(SlowClose())
        await anext(gen)
        t = time.perf_counter()
        await gen.aclose()
        return time.perf_counter() - t

    assert asyncio.run(main()) < 1.0
    assert env.spans()[-1]["outcome"] == "cancelled"


class SlowFinally:
    name = "fake"

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        try:
            await asyncio.Event().wait()
            yield Chunk(0, "never\n")
        finally:
            await asyncio.sleep(2.0)


@pytest.mark.timing
def test_cancel_while_waiting_is_bounded_even_with_a_slow_provider_cleanup(tmp_path: Path) -> None:
    import time

    env = Env(tmp_path)

    async def main() -> float:
        task = asyncio.create_task(collect(env.run(SlowFinally(), first_chunk_timeout_s=5)))
        await asyncio.sleep(0.01)
        t = time.perf_counter()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return time.perf_counter() - t

    assert asyncio.run(main()) < 0.5
    assert env.spans()[-1]["outcome"] == "cancelled"


def test_a_provider_timeout_is_recorded_as_timeout(tmp_path: Path) -> None:
    env = Env(tmp_path)
    with pytest.raises(ProviderTimeout):
        asyncio.run(collect(env.run(Raw(exc=ProviderTimeout("slow")))))
    assert env.spans()[-1]["outcome"] == "timeout"
