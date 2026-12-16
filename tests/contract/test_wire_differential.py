"""F002: JSON Schema and the pydantic models must agree on every single-field mutation of every valid fixture.

Two known differences are excluded on purpose and documented in protocol/CHANGELOG.md: whole-number floats
(JSON Schema counts 1.0 as an integer; strict models and the canonical-fixture check reject it) and lone
UTF-16 surrogates (jsonschema accepts them; the models reject them). Peers must reject both.
"""

import copy
import functools
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from hc.wire import codec

ROOT = Path(__file__).parents[2]
SCHEMA = ROOT / "protocol/schema"
VALID = ROOT / "protocol/fixtures/valid"
BASE = "https://handcuffs.local/protocol/v1/"
I64, I32 = 9223372036854775807, 2147483647

INTS = [0, -1, 1, 50, 51, 100, 101, 5000, 5001, 120000, 120001, I32, I32 + 1, -I32 - 1, -I32 - 2,
        1000000, 1000001, -1000001, I64, I64 + 1]  # fmt: skip
STRINGS = ["", "x", "a" * 64, "a" * 65, "a" * 200, "a" * 201, "a" * 255, "a" * 256, "a" * 500, "a" * 501,
           "a" * 2000, "a" * 2001, "a" * 4000, "a" * 4001, "🙂" * 2000, "🙂" * 2001, "e1\n", "e0", "e1234567",
           "fp_0123456789ABCDEF", "#ABCDEF", "agt_session", "agt_x", "com.x\n", "a b", "\n"]  # fmt: skip
OTHER: list[Any] = [None, True, False, [], {}, [1], 0.5]


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


@functools.cache
def _validator(type_name: str) -> Draft202012Validator:
    resources = [
        (BASE + p.relative_to(SCHEMA).as_posix(), Resource.from_contents(_load(p)))
        for p in SCHEMA.rglob("*.json")
    ]
    return Draft202012Validator(
        _load(SCHEMA / f"messages/{type_name}.schema.json"), registry=Registry().with_resources(resources)
    )


def _leaves(obj: Any, path: tuple[str | int, ...] = ()) -> Iterator[tuple[tuple[str | int, ...], Any]]:
    if path:
        yield path, obj
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield from _leaves(value, (*path, key))
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            yield from _leaves(value, (*path, index))


def _mutants(base: Any, path: tuple[str | int, ...], current: Any) -> Iterator[Any]:
    def with_value(value: Any) -> Any:
        out = copy.deepcopy(base)
        target = out
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        return out

    values: list[Any] = [*OTHER, *INTS, *STRINGS]
    if isinstance(current, str):
        values += [current + "\n", current + "\r", "\n" + current, current + " ", current.upper()]
    if isinstance(current, dict):
        values.append({**current, "zz": 1})
    if isinstance(current, list) and current:
        values += [current + current[:1], []]
    for value in values:
        yield with_value(value)
    if isinstance(path[-1], str):
        out = copy.deepcopy(base)
        target = out
        for key in path[:-1]:
            target = target[key]
        del target[path[-1]]
        yield out


def _model_accepts(msg: Any) -> bool:
    try:
        codec.parse(json.dumps(msg, ensure_ascii=False))
    except ValueError:
        return False
    return True


@pytest.mark.parametrize("path", sorted(VALID.glob("*.json")), ids=lambda p: p.stem)
def test_schema_and_models_agree_on_single_field_mutations(path: Path) -> None:
    base = _load(path)
    validator = _validator(path.stem.split("--")[0])
    disagreements = []
    for leaf, current in _leaves(base):
        if leaf == ("type",):
            continue  # changing the type selects a different schema; covered by the message-level tests
        for mutant in _mutants(base, leaf, current):
            schema_ok = validator.is_valid(mutant)
            if schema_ok != _model_accepts(mutant):
                disagreements.append(
                    f"{'/'.join(map(str, leaf))}: schema={'accepts' if schema_ok else 'rejects'}"
                )
    assert not disagreements, sorted(set(disagreements))[:20]
