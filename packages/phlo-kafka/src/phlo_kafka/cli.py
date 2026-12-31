"""Kafka CLI commands: status and topic lag inspection."""

from __future__ import annotations

import click
from phlo.cli import show
from phlo.cli.output import command_failed_error


@click.command(name="kafka")
@click.argument("kafka_args", nargs=-1, type=click.UNPROCESSED)
@click.pass_context
def kafka_group(ctx: click.Context, kafka_args: tuple[str, ...]) -> None:
    """Interact with the Kafka broker (status, topics)."""
    args = list(kafka_args)
    if not args or args[0] in {"-h", "--help", "help"}:
        show.raw(ctx.get_help())
        return
    command = args.pop(0)
    if command == "status":
        _status()
        return
    if command == "topics":
        _topics()
        return
    raise click.UsageError(f"There is no command {command!r} here.", ctx=ctx)


def _status() -> None:
    from phlo_kafka.resource import KafkaResource

    try:
        KafkaResource().topics()
    except RuntimeError as exc:
        raise command_failed_error("kafka status", details=[str(exc)]) from exc
    show.answer("✓", "Kafka answers", next=[("phlo kafka topics", "see its topics")])


def _topics() -> None:
    from phlo_kafka.resource import KafkaResource

    try:
        topics = KafkaResource().topics()
    except RuntimeError as exc:
        raise command_failed_error("kafka topics", details=[str(exc)]) from exc
    if not topics:
        show.line("Kafka has no topics yet.")
    for topic in topics:
        show.line(topic)
