# Load messages from Kafka

Kafka is a service that programs send messages to, such as "this order was paid". It keeps the messages in lists, called *topics*. This guide loads the messages of a topic into a table, every few minutes.

Phlo reads messages in batches. It does not react to each message as it arrives. If you are not sure whether batches are enough for you, read [Batch and streaming](../concepts/batch-and-streaming.md).

## Before you start

- A project. A puddle, a pond and a lake all work.
- Messages that are JSON objects, such as `{"event_id": "a1", "page": "/home"}`, each with a field that no two events share.

Add the package:

```bash
uv add phlo-kafka
```

On a pond or a lake, restart the services, so that they install it too:

```bash
uv run phlo services restart
```

## 1. Say where Kafka is

**If you already have Kafka,** give its address under `env:` in `phlo.yaml`:

```yaml
env:
  KAFKA_BOOTSTRAP_SERVERS: broker-1.example.com:9092
  KAFKA_SECURITY_PROTOCOL: SASL_SSL
  KAFKA_SASL_MECHANISM: PLAIN
  KAFKA_SASL_USERNAME: your-api-key
```

Then store the password:

```bash
uv run phlo secrets set KAFKA_SASL_PASSWORD
```

If your Kafka needs no sign-in, the `KAFKA_BOOTSTRAP_SERVERS` line is enough. The [README of `phlo-kafka`](../../packages/phlo-kafka/README.md) lists the settings for certificates.

**If you have none and want to try it out,** add Kafka to the project. This needs Docker, even on a puddle:

```bash
uv run phlo services add kafka
```

Check that Phlo can reach it, and see which topics it has:

```bash
uv run phlo kafka status
uv run phlo kafka topics
```

## 2. Describe the load

Save this as `workflows/ingestion/clicks.py`:

```python
from phlo_kafka.assets import phlo_kafka_consumer

phlo_kafka_consumer(
    name="clicks",
    topic_pattern="clicks",
    destination_table="raw.clicks",
    unique_key="event_id",
    group="web",
    schema={"event_id": "string", "page": "string", "seconds": "double"},
    cron="*/5 * * * *",
)
```

- `topic_pattern` is the topic. To read several topics into one table, start it with `^`: `^clicks-.*` reads each topic whose name starts with `clicks-`.
- `unique_key` is the field that no two events share.
- `schema` is optional. It gives the type of each field: `int`, `long`, `float`, `double`, `string`, `boolean`, `object` or `array`.
- `cron` sets when the load runs, here every five minutes.

## 3. Run it

```bash
uv run phlo materialize web.clicks
uv run phlo query "SELECT * FROM raw.clicks LIMIT 5"
```

The asset is called `<group>.<name>`.

The first run starts with the oldest message that Kafka still has. Each later run carries on where the last one stopped. A run reads at most 10,000 messages. If more than that arrive between two runs, run the load more often or raise `max_records_per_batch`.

## What happens to each message

- **The same message twice** gives one row. Kafka sometimes delivers a message again, and Phlo then updates the row with that `unique_key`. If a batch has several messages with one key, the last one counts.
- **A new field** becomes a new column.
- **A message that is not a JSON object, or has no `unique_key`,** goes to another topic, called `clicks.dlq`, which collects the messages that could not be loaded. The rest of the batch is loaded.
- **A value that does not fit `schema`,** such as text where a number belongs, stops the load. The message goes to `clicks.dlq`, and none of that batch counts as read. Change `schema`, or ask whoever sends the messages to fix them, then run the load again.
- **A message without a value,** which in Kafka means that something has been deleted, is skipped. The row stays in your table.

Look in `clicks.dlq` now and then, with whichever tool you use to read Kafka. If your Kafka does not create topics by itself, create `clicks.dlq` before the first run.

## Related

- [Every option and setting](../../packages/phlo-kafka/README.md)
- [Send alerts](send-alerts.md), to hear when a load stops
- [Transform with Phlo Transform](transform-with-phlo-transform.md) or [with dbt](transform-with-dbt.md), to shape what was loaded
