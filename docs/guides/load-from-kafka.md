# Load messages from Kafka

Kafka is a service that programs send messages to, such as "this order was paid". Messages are kept in lists, called *topics*. This guide loads the messages of a topic into a table, every few minutes.

Phlo reads messages in batches. It does not react to each message as it comes. If you wonder which of the two you need, read [Batch and streaming](../concepts/batch-and-streaming.md).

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

**You already have a Kafka.** Name it under `env:` in `phlo.yaml`:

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

If your Kafka asks for no sign-in, the first of the four lines is enough. The [README of `phlo-kafka`](../../packages/phlo-kafka/README.md) lists the settings for certificates.

**You have none, and want one to try.** Add one to the project. It needs Docker, also on a puddle:

```bash
uv run phlo services add kafka
```

Check that Phlo reaches it, and which topics there are:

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

- `topic_pattern` is the topic. To read several into one table, start it with `^`: `^clicks-.*` reads each topic whose name starts with `clicks-`.
- `unique_key` is the field that no two events share.
- `schema` is optional. It says what type each field has: `int`, `long`, `float`, `double`, `string`, `boolean`, `object` or `array`.
- `cron` says when to run, here every five minutes.

## 3. Run it

```bash
uv run phlo materialize web.clicks
uv run phlo query "SELECT * FROM raw.clicks LIMIT 5"
```

The asset is called `<group>.<name>`.

The first run starts with the oldest message that Kafka still has. Each run after it goes on where the last one stopped, and reads at most 10,000 messages. If more than that arrive between two runs, run it more often or raise `max_records_per_batch`.

## What happens to each message

- **The same message twice** gives one row. Kafka sometimes delivers a message again, and Phlo then updates the row with that `unique_key`. If a batch has several messages with one key, the last one counts.
- **A new field** becomes a new column.
- **A message that is not a JSON object, or has no `unique_key`,** goes to another topic, called `clicks.dlq`. The rest of the batch is loaded.
- **A value that does not fit `schema`,** such as text where a number belongs, stops the load. The message goes to `clicks.dlq`, and nothing of that batch counts as read. Change `schema`, or have the sender fixed, and run it again.
- **A message without a value,** which Kafka uses to say that something is deleted, is skipped. The row stays.

Look into `clicks.dlq` now and then, with whatever tool you read Kafka with. If your Kafka does not create topics by itself, create that one before the first run.

## Related

- [Every option and setting](../../packages/phlo-kafka/README.md)
- [Send alerts](send-alerts.md), to hear about a load that stopped
- [Transform with Phlo Transform](transform-with-phlo-transform.md) or [with dbt](transform-with-dbt.md), to shape what was loaded
