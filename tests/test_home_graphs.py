"""The file that says which graphs Observatory's Home page shows."""

from __future__ import annotations

from pathlib import Path

import pytest

from phlo.exceptions import PhloConfigError
from phlo.home_graphs import FILE, HomeGraph, check_graphs, chosen_graphs, graphs_in, plan_graphs
from phlo.semantic.definitions import load_semantic_layer

METRICS = """
semantic_models:
  - name: orders
    table: marts.orders
    dimensions:
      - {name: city}
      - {name: ordered_on, type: time}
    measures:
      - {name: amount, agg: sum}
      - {name: mean_amount, agg: avg, expr: amount}
metrics:
  - {name: revenue, type: simple, measure: amount}
  - {name: order_value, type: simple, measure: mean_amount}
"""
WRITTEN = """\
# What the shop looks at each morning.
graphs:
  # The one that counts.
  - metric: revenue
  - metric: revenue
    by: city
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "domains/shop/metrics").mkdir(parents=True)
    (tmp_path / "domains/shop/metrics/shop.yml").write_text(METRICS)
    (tmp_path / "observatory").mkdir()
    return tmp_path


def test_a_project_without_the_file_leaves_the_choice_to_observatory(tmp_path: Path) -> None:
    assert chosen_graphs(tmp_path) is None
    assert graphs_in("# nothing yet\n") is None
    assert graphs_in("graphs: []\n") == []


def test_moving_a_graph_keeps_the_comments(project: Path) -> None:
    (project / FILE).write_text(WRITTEN)
    first, second = chosen_graphs(project) or []
    planned = plan_graphs(project, [second, first, HomeGraph(metric="order_value", days=14)])
    assert planned.path == FILE
    assert graphs_in(planned.content) == [
        second,
        first,
        HomeGraph(metric="order_value", days=14),
    ]
    assert planned.content.startswith("# What the shop looks at each morning.\n")
    # What is above a graph goes where the graph goes.
    assert "  # The one that counts.\n  - metric: revenue\n" in planned.content


def test_each_graph_keeps_its_own_comment_wherever_it_goes(project: Path) -> None:
    by_day, by_city, orders = (
        "  # By day, for the shop.\n  - metric: revenue\n",
        "  # By city, for sales.\n  - metric: revenue\n    by: city\n    days: 7 # a week\n",
        "  # What people pay.\n  - metric: order_value\n",
    )
    (project / FILE).write_text(f"graphs:\n{by_day}{by_city}{orders}")
    first, second, third = chosen_graphs(project) or []

    def written(*graphs: HomeGraph) -> str:
        return plan_graphs(project, graphs).content

    assert written(third, second, first) == f"graphs:\n{orders}{by_city}{by_day}"
    assert written(second, third) == f"graphs:\n{by_city}{orders}"
    longer = second.model_copy(update={"most": 3})
    changed = written(longer, first)
    assert changed.startswith("graphs:\n  # By city, for sales.\n  - metric: revenue\n")
    assert changed.endswith(by_day)


def test_the_choice_can_go_back_to_observatory(project: Path) -> None:
    (project / FILE).write_text(WRITTEN)
    planned = plan_graphs(project, None)
    assert graphs_in(planned.content) is None
    assert "# What the shop looks at each morning." in planned.content


@pytest.mark.parametrize(
    ("graph", "said"),
    [
        ("{metric: revenue, most: 3}", "only counts together with by"),
        ("{metric: revenue, days: 200}", "at most 92 days"),
        ("{metric: revenue, by: city, days: 0}", "graphs.0.days"),
        ("{metric: revenue, colour: red}", "graphs.0.colour"),
    ],
)
def test_a_graph_that_is_written_wrongly_is_named(graph: str, said: str) -> None:
    with pytest.raises(PhloConfigError) as refused:
        graphs_in(f"graphs:\n  - {graph}\n")
    assert FILE in refused.value.message
    assert said in " ".join(refused.value.suggestions)


@pytest.mark.parametrize(
    ("graph", "said"),
    [
        ("{metric: gone}", "no metric called gone"),
        ("{metric: revenue, by: gone}", "cannot be split by gone"),
        ("{metric: revenue, by: ordered_on}", "is a date"),
        ("{metric: order_value, by: city, share: true}", "does not add up"),
    ],
)
def test_a_graph_that_the_metrics_cannot_fill_is_refused(
    project: Path, graph: str, said: str
) -> None:
    (project / FILE).write_text(f"graphs:\n  - {graph}\n")
    with pytest.raises(PhloConfigError) as refused:
        check_graphs(project, load_semantic_layer(project))
    assert said in " ".join(refused.value.suggestions)


def test_graphs_that_can_be_filled_pass(project: Path) -> None:
    (project / FILE).write_text(WRITTEN)
    check_graphs(project, load_semantic_layer(project))
