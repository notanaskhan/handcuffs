"""F084: ProviderRequest.images validation, Chunk.truncated, and ttft only on a non-empty chunk."""

import asyncio
import base64
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest

from hc.providers.base import Chunk, ProviderRequest, valid_chunk
from hc.providers.http_common import MAX_IMAGE_BYTES, MAX_IMAGES, png_data_url
from unit.providers.compat_helpers import PNG, request
from unit.providers.test_providers import Env, collect

MAGIC = b"\x89PNG\r\n\x1a\n"


def test_images_default_empty() -> None:
    assert request().images == ()


def test_up_to_four_pngs_accepted() -> None:
    assert len(request(images=(PNG,) * MAX_IMAGES).images) == 4 == MAX_IMAGES


def test_limit_is_exactly_4_mib() -> None:
    assert MAX_IMAGE_BYTES == 4 * 1024 * 1024
    request(images=(MAGIC + b"\0" * (MAX_IMAGE_BYTES - len(MAGIC)),))
    with pytest.raises(ValueError, match="4 MiB"):
        request(images=(MAGIC + b"\0" * (MAX_IMAGE_BYTES - len(MAGIC) + 1),))


@pytest.mark.parametrize(("images", "error"), [
    ([PNG], TypeError),
    ((bytearray(PNG),), TypeError),
    (("iVBORw0KGgo=",), TypeError),
    ((b"GIF89a-fake",), ValueError),
    ((b"",), ValueError),
    ((PNG,) * 5, ValueError),
    (None, TypeError),
])  # fmt: skip
def test_bad_images_rejected(images: Any, error: type[Exception]) -> None:
    with pytest.raises(error):
        request(images=images)


def test_png_data_url() -> None:
    assert png_data_url(PNG) == "data:image/png;base64," + base64.b64encode(PNG).decode()


def test_chunk_truncated_defaults_false_and_is_checked() -> None:
    assert Chunk(0, "x").truncated is False
    assert valid_chunk(Chunk(0, "", truncated=True))
    assert not valid_chunk(Chunk(0, "", truncated=1))  # type: ignore[arg-type]
    assert not valid_chunk(Chunk(0, "", truncated=None))  # type: ignore[arg-type]


class Scripted:
    name = "fake"

    def __init__(self, chunks: list[Chunk], sleep: Any) -> None:
        self.chunks = chunks
        self.sleep = sleep

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Chunk]:
        for chunk in self.chunks:
            await self.sleep(0.01)
            yield chunk


def test_empty_chunk_does_not_fire_ttft(tmp_path: Path) -> None:
    env = Env(tmp_path)
    provider = Scripted([Chunk(0, ""), Chunk(1, "tap"), Chunk(2, "", truncated=True)], env.sleep)
    got = asyncio.run(collect(env.run(provider, first_chunk_timeout_s=1, idle_timeout_s=1)))
    assert len(got) == 3
    spans = env.spans()
    assert [s["span"] for s in spans] == ["ttft", "inference"] and spans[0]["ms"] == 20.0


def test_only_a_truncated_chunk_logs_no_ttft(tmp_path: Path) -> None:
    env = Env(tmp_path)
    provider = Scripted([Chunk(0, "", truncated=True)], env.sleep)
    asyncio.run(collect(env.run(provider, first_chunk_timeout_s=1, idle_timeout_s=1)))
    assert [s["span"] for s in env.spans()] == ["inference"]
