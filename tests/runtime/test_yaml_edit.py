"""Change one value in a YAML file that people write."""

import pytest

from phlo.yaml_edit import YamlNotEditable, add, put
from phlo.yaml_reader import load_yaml


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("a: old  # why\nb: 1\n", "a: new  # why\nb: 1\n"),
        ("a: |\n  old\n  text\nb: 1\n", "a: new\nb: 1\n"),
        ("b: 1\n# more\nc: 2\n", "b: 1\na: new\n# more\nc: 2\n"),
        ("{b: 1}\n", "{b: 1, a: new}\n"),
        ("b: 1", "b: 1\na: new\n"),
    ],
)
def test_the_rest_of_the_file_stays(before: str, after: str) -> None:
    assert put(before, ["a"], "new") == after


@pytest.mark.parametrize("value", ["yes", "a: b # c", "'quoted' \"twice\"", "", "{x}, [y]", "é"])
def test_any_text_comes_back_as_it_was(value: str) -> None:
    for text in ("items:\n  - name: x\n", "items: [{name: x}]\n"):
        assert load_yaml(put(text, ["items", 0, "said"], value))["items"][0]["said"] == value


def test_an_item_goes_at_the_end_of_its_list() -> None:
    text = "items:\n- name: x\n  # about x\nmore: 1\n"
    assert load_yaml(add(text, ["items"], {"name": "y"})) == {
        "items": [{"name": "x"}, {"name": "y"}],
        "more": 1,
    }
    assert "# about x" in add(text, ["items"], {"name": "y"})
    assert load_yaml(add("", ["items"], {"name": "y"})) == {"items": [{"name": "y"}]}
    assert load_yaml(add("a: 1\n", ["items"], {"name": "y"})) == {"a": 1, "items": [{"name": "y"}]}


@pytest.mark.parametrize("text", ["items: []\n", "items: [{name: x}]\n", "items: *gone\n"])
def test_what_cannot_be_changed_in_place_is_refused(text: str) -> None:
    with pytest.raises(YamlNotEditable):
        add(text, ["items"], {"name": "y"})


def test_a_value_that_is_used_twice_is_not_changed_behind_someones_back() -> None:
    with pytest.raises(YamlNotEditable):
        put("a: &both {said: old}\nb: *both\n", ["b", "said"], "new")
