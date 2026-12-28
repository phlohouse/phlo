"""Checks that a page gives its words and its data, and nothing that only draws it."""

from __future__ import annotations

from phlo_api.page_words import words_of


def test_a_chart_gives_the_rows_behind_it_once() -> None:
    link = '<a download="rows.csv" href="data:text/csv;charset=utf-8,city,sold%0D%0ALeeds,4%0D%0A">a file</a>'
    page = f"""<head><title>No</title><style>p {{}}</style></head><body>
        <header>Menu {link}</header><h1>Sales &amp; more</h1>
        <figure><svg><text>drawn</text></svg>{link}{link}</figure>
        <script>const no = 1</script>
        <table><tr><th>city</th><th>sold</th></tr><tr><td>York</td><td>2</td></tr></table>
        <p>All
           done.</p></body>"""

    assert words_of(page).splitlines() == [
        "Sales & more",
        "a filea file",
        "city | sold",
        "York | 2",
        "All done.",
        "rows.csv",
        "city,sold",
        "Leeds,4",
    ]


def test_a_fragment_without_a_body_is_read_whole() -> None:
    assert words_of("<p>one<br>two<pre>a\n  b</pre>") == "one\ntwo\na\nb"
