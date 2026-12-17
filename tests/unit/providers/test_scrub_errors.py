"""F087: `ProviderError` str, repr and args are scrubbed and idempotent; fixed messages stay byte for byte."""

import pickle
import traceback
from typing import Any

import pytest

from hc.providers import http_common as http
from hc.providers import http_stream as core
from hc.providers.base import ProviderError, ProviderTimeout

FAKE = "sk-ant-FAKE-notreal-0003"
ENV = "HC_TEST_OPENAI_KEY"


class HTTPErr(ProviderError):
    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"HTTP {status}: {body}")


def texts(err: BaseException) -> list[str]:
    return [str(err), repr(err), repr(err.args), "".join(traceback.format_exception(err))]


@pytest.mark.parametrize("kind", [ProviderError, ProviderTimeout])
def test_str_repr_and_args_are_scrubbed(kind: type[ProviderError]) -> None:
    err = kind(f"upstream: Bearer {FAKE} x-api-key: {FAKE}")
    for text in texts(err):
        assert "FAKE" not in text, text
    assert repr(err).startswith(kind.__name__ + "(")


def test_a_subclass_with_its_own_init_is_scrubbed() -> None:
    err = HTTPErr(401, f"Incorrect API key provided: {FAKE}")
    assert all("FAKE" not in t for t in texts(err))
    assert str(err).startswith("HTTP 401: ")


def test_non_string_args_are_scrubbed() -> None:
    err = ProviderError({"x-api-key": FAKE}, 401)
    assert all("FAKE" not in t for t in texts(err))


def test_args_assigned_later_are_scrubbed() -> None:
    err = ProviderError("fine")
    err.args = (f"token={FAKE}",)
    assert all("FAKE" not in t for t in texts(err))


def test_the_env_key_value_is_masked(monkeypatch: Any) -> None:
    monkeypatch.setenv("HC_ERRTEST_KEY", "plainFAKEvalue46")
    err = ProviderError("server echoed plainFAKEvalue46")
    assert str(err) == "server echoed [redacted]"


def test_scrubbing_is_idempotent() -> None:
    err = ProviderError(f"a Bearer {FAKE} b")
    again = ProviderError(str(err))
    assert str(again) == str(err) and again.args == err.args
    assert str(ProviderError("[redacted]")) == "[redacted]"


def test_pickle_round_trip_stays_clean() -> None:
    err = pickle.loads(pickle.dumps(ProviderTimeout(f"late {FAKE}")))
    assert isinstance(err, ProviderTimeout) and "FAKE" not in str(err)


FIXED = [
    http.MISSING_KEY.format(env=ENV), http.BAD_KEY.format(env=ENV), http.BAD_URL, http.URL_PARTS,
    http.CONTENT_TYPE, http.CONTENT_ENCODING, "HTTP 401", "HTTP 401 (code 401)", "HTTP 429 (code 429)",
    "HTTP 500", core.MALFORMED, core.SHAPE, core.EVENT_TYPE, core.ENDED_EARLY, core.TOO_MANY, core.DEADLINE,
    core.MID_STREAM, core.MID_STREAM + " (code 500)", "timed out", "connect failed", "proxy error",
    "protocol error", "network error", "decoding error", "request failed", "provider request failed",
    "no first chunk in time", "stream stalled", "provider yielded something that is not a valid chunk",
]  # fmt: skip


@pytest.mark.parametrize("message", FIXED)
def test_fixed_messages_are_unchanged(monkeypatch: Any, message: str) -> None:
    monkeypatch.setenv(ENV, "sk-test-FAKE0000notarealkey0000000000")
    for kind in (ProviderError, ProviderTimeout):
        err = kind(message)
        assert str(err) == message and err.args == (message,)
        assert repr(err) == f"{kind.__name__}({message!r})"
