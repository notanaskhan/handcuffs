"""F003: write the Swift differential corpus and invalid-fixture expectations into app/.build (not the repo).

    uv run --locked python tools/gen_protocol_corpus.py

app/.build/protocol-corpus.jsonl: one JSON object per line, {"line": <message text>, "expect": "accept" |
"reject", "canonical": <Python canonical text> | null, "case": <label>}. The verdict is jsonschema's, from
the F002 single-field mutation generator, plus Swift-only extras (control characters, U+2028, non-BMP...)
and type swaps. The two documented differences (whole-number floats, lone surrogates) are added as
"reject": JSON Schema accepts them, peers must not.

app/.build/protocol-invalid-expect.json: for each invalid fixture, every (keyword, JSON pointer) pair
jsonschema reports, including nested anyOf/oneOf context. Swift's first schema error must be one of them.
"""

import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "brain"), str(ROOT / "tests")]

from jsonschema import Draft202012Validator, ValidationError  # noqa: E402
from referencing import Registry, Resource  # noqa: E402

from contract.test_wire_differential import _leaves, _mutants, _validator  # noqa: E402

SCHEMA = ROOT / "protocol/schema"
FIXTURES = ROOT / "protocol/fixtures"
OUT = ROOT / "app/.build"
BASE = "https://handcuffs.local/protocol/v1/"
EXTRA_STRINGS = [
    *(chr(c) for c in range(0x20)),
    # DEL, NEL, NBSP, line and paragraph separators, BOM, Kelvin sign
    *(chr(c) for c in (0x7F, 0x85, 0xA0, 0x2028, 0x2029, 0xFEFF, 0x212A)),
    "a\u0000b",
    "e\u0301",
    "\U0001f600",
    "\U0001d11ex",
]


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"


def pointer(path: Any) -> str:
    return "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in path)


def _set_leaf(base: Any, path: tuple[str | int, ...], value: Any) -> Any:
    out = json.loads(json.dumps(base))
    target = out
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return out


def _type_of(msg: Any) -> str | None:
    t = msg.get("type") if isinstance(msg, dict) else None
    return t if isinstance(t, str) else None


def _row(msg: Any, case: str, text: str | None = None, expect: str | None = None) -> dict[str, Any]:
    if expect is None:
        type_name = _type_of(msg)
        ok = type_name is not None and (SCHEMA / f"messages/{type_name}.schema.json").exists()
        expect = "accept" if ok and _validator(str(type_name)).is_valid(msg) else "reject"
    line = text if text is not None else json.dumps(msg, ensure_ascii=False)
    return {"line": line, "expect": expect, "canonical": canonical(msg) if expect == "accept" else None,
            "case": case}  # fmt: skip


def corpus() -> Iterator[dict[str, Any]]:
    types = sorted(p.name.removesuffix(".schema.json") for p in (SCHEMA / "messages").glob("*.json"))
    for path in sorted((FIXTURES / "valid").glob("*.json")):
        base = json.loads(path.read_text(encoding="utf-8"))
        yield _row(base, path.stem)
        for other in types:
            if other != base["type"]:
                yield _row({**base, "type": other}, f"{path.stem}:type={other}")
        for leaf, current in _leaves(base):
            if leaf == ("type",):
                continue
            label = f"{path.stem}:{'/'.join(map(str, leaf))}"
            for mutant in _mutants(base, leaf, current):
                yield _row(mutant, label)
            for value in EXTRA_STRINGS:
                yield _row(_set_leaf(base, leaf, value), label + ":extra")
                if isinstance(current, str):
                    yield _row(_set_leaf(base, leaf, current + value), label + ":extra-suffix")
            # Documented differences (protocol/CHANGELOG.md): JSON Schema accepts both, peers reject both.
            if isinstance(current, int) and not isinstance(current, bool):
                yield _row(_set_leaf(base, leaf, float(current)), label + ":whole-float", expect="reject")
            if isinstance(current, str):
                mutant = _set_leaf(base, leaf, current + "\ud800")
                yield _row(mutant, label + ":lone-surrogate", json.dumps(mutant), "reject")


def _all_errors(errors: Any) -> Iterator[ValidationError]:
    for error in errors:
        yield error
        yield from _all_errors(error.context or [])


def invalid_expectations() -> dict[str, list[list[str]]]:
    resources = [
        (BASE + p.relative_to(SCHEMA).as_posix(), Resource.from_contents(json.loads(p.read_text("utf-8"))))
        for p in SCHEMA.rglob("*.json")
    ]
    registry = Registry().with_resources(resources)

    def pairs(schema_file: str, instance: Any) -> list[list[str]]:
        schema = json.loads((SCHEMA / schema_file).read_text("utf-8"))
        errors = Draft202012Validator(schema, registry=registry).iter_errors(instance)
        found = {(str(e.validator), pointer(e.absolute_path)) for e in _all_errors(errors)}
        assert found, f"{schema_file}: invalid fixture has no schema error"
        return sorted([k, p] for k, p in found)

    out: dict[str, list[list[str]]] = {}
    for path in sorted((FIXTURES / "invalid").glob("*.json")):
        out["invalid/" + path.stem] = pairs(
            f"messages/{path.stem.split('--')[0]}.schema.json", json.loads(path.read_text("utf-8"))
        )
    for path in sorted((FIXTURES / "envelope/invalid").glob("*.json")):
        instance = json.loads(path.read_text("utf-8"))
        out["envelope/invalid/" + path.stem] = pairs("envelope.schema.json", instance)
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = 0
    with (OUT / "protocol-corpus.jsonl").open("w", encoding="utf-8") as fh:
        for row in corpus():
            fh.write(json.dumps(row) + "\n")
            rows += 1
    (OUT / "protocol-invalid-expect.json").write_text(json.dumps(invalid_expectations(), indent=1) + "\n")
    print(f"wrote {rows} corpus rows to {OUT / 'protocol-corpus.jsonl'}")


if __name__ == "__main__":
    main()
