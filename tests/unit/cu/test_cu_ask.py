"""v0.2 ask_user: the model asks the user to choose; the task ends as an ask with the question shown."""

from hc.cu import ask


def _call(question: object, choices: object = None, call_id: str = "toolu_ask_1") -> dict[str, object]:
    data: dict[str, object] = {"question": question}
    if choices is not None:
        data["choices"] = choices
    return {"type": "tool_use", "id": call_id, "name": "ask_user", "input": data}


def test_the_question_lists_its_choices() -> None:
    got = ask.question(_call("Which Jordan?", ["Jordan Lee", "Jordan Park"]))
    assert got == "Which Jordan? Jordan Lee, or Jordan Park."


def test_a_question_alone_or_bad_input() -> None:
    assert ask.question(_call("Which file?", [])) == "Which file?"
    assert ask.question(_call("")) is None
    assert ask.question(_call(3)) is None
    assert ask.question({"name": "ask_user", "input": "x"}) is None


def test_control_characters_and_length_are_bounded() -> None:
    got = ask.question(_call("Which\u0007 one?" + "x" * 500, ["a‮b"] * 9))
    assert got is not None and "\u0007" not in got and "‮" not in got
    assert got.count(",") <= ask.CHOICES_MAX


def test_it_is_only_a_custom_tool() -> None:
    assert ask.is_ask(_call("q")) and not ask.is_ask({**_call("q"), "toolset_name": "computer"})
