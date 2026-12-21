"""F063 (docs/sprints/F063.md § 0.2, T7): the planner can never produce the undo's `put … at range`.

Only `hc.act.undo` builds that Action; the parser's put positions stay end | start | selection | replace.
"""

import inspect

import pytest

from hc.lang import parser
from hc.lang.parser import Command, ParseError, parse_line


@pytest.mark.parametrize(
    "line",
    [
        'put e7 "x" at range',
        'put e7 "x" range',
        'put e7 "" at range',
        'put e7 "x" at range 4 4',
    ],
)
def test_a_range_put_is_a_parse_error(line: str) -> None:
    assert isinstance(parse_line(line, 1), ParseError)


def test_no_put_the_parser_makes_has_a_range_position() -> None:
    for where in ("", " at end", " at start", " at selection", " replace"):
        result = parse_line(f'put e7 "x"{where}', 1)
        assert isinstance(result, Command) and result.args["at"] != "range"
        assert set(result.args) == {"text", "at"}


def test_range_is_in_no_parser_position_table() -> None:
    assert '"range"' not in inspect.getsource(parser)
