# phlo-kafka

Kafka ingestion service plugin for Phlo. [Load messages from Kafka](../../docs/guides/load-from-kafka.md) has the steps.

## Description

`phlo-kafka` runs a pinned KRaft-mode Apache Kafka broker and provides
checkpoint-driven consumer assets. Kafka delivery is **at-least-once**; Iceberg
results are **effectively-once**: every consumed batch claims its offset range
in the durable ingestion checkpoint store, lands through an
idempotent merge on a declared unique key, records the output snapshot, and
commits only after audit and promotion. An exact replay of a committed batch
skips the merge and finishes the broker commit using the checkpoint's saved
ranges. Batch identity includes the source, destination, consumer group, and
every partition's start and end offsets. A retry containing additional records
is a new batch and merges those records using the declared unique key.

Schema policy is enforced per batch: additive compatible changes auto-register;
incompatible changes halt the consumer, retain the source offsets uncommitted,
and route the offending records to a dead-letter topic so an explicit schema
migration is required.

Message values must be JSON objects. A message that is not one, or that has no
value for the unique key, goes to the dead-letter topic and the rest of the batch
is written. A message without a value (a deletion marker) is skipped; it does not
delete the row. When a batch has several messages with one key, the last one wins.

Lineage records the consumed topic/partition/offset ranges with the exact
output snapshot id.

## Installation

```bash
uv add phlo-kafka
# or
phlo plugin install kafka
```

## Configuration

| Variable | Default | Description |
| -------- | ------- | ----------- |
| `KAFKA_PORT` | `10021` | Kafka broker host port |
| `KAFKA_RETENTION_MS` | `604800000` | Source topic retention (7 days) |
| `KAFKA_DEAD_LETTER_SUFFIX` | `.dlq` | Dead-letter topic suffix |

The checkpoints are kept in the project's PostgreSQL if it has one, and otherwise
in the project, in `.phlo/state/kafka/checkpoints.sqlite`.

### A broker outside the stack

To read from a broker that you already have, such as a hosted one, name it in `.env`:

```bash
KAFKA_BOOTSTRAP_SERVERS=broker-1.example.com:9092,broker-2.example.com:9092
KAFKA_SECURITY_PROTOCOL=SASL_SSL
KAFKA_SASL_MECHANISM=PLAIN
KAFKA_SASL_USERNAME=your-api-key
```

Store the password, then ask the broker for its topics:

```bash
uv run phlo secrets set KAFKA_SASL_PASSWORD
uv run phlo kafka topics
```

| Variable | Default | Description |
| -------- | ------- | ----------- |
| `KAFKA_SECURITY_PROTOCOL` | `PLAINTEXT` | `SSL` encrypts, `SASL_SSL` also signs in, `SASL_PLAINTEXT` signs in without encryption |
| `KAFKA_SASL_MECHANISM` | `PLAIN` | `PLAIN`, `SCRAM-SHA-256` or `SCRAM-SHA-512` |
| `KAFKA_SSL_CA_LOCATION` | none | Certificate authority file, for a broker with a private one |
| `KAFKA_SSL_CERTIFICATE_LOCATION`, `KAFKA_SSL_KEY_LOCATION`, `KAFKA_SSL_KEY_PASSWORD` | none | Certificate and key that Phlo shows the broker |

If the broker does not create topics by itself, create the dead-letter topic
(`<topic>.dlq`) before the first run.

## Usage

```python
from phlo_kafka.assets import phlo_kafka_consumer

phlo_kafka_consumer(
    name="events",
    topic_pattern="events",
    destination_table="bronze.events",
    unique_key="event_id",
    group="ingestion",
    schema={"event_id": "string", "amount": "double"},
    cron="*/5 * * * *",
)
```

`schema` is optional. It sets column types (`int`, `long`, `float`, `double`,
`string`, `boolean`, `object` or `array`) and refuses values that do not fit. The
unique key is one field, or a list of fields if the table store can merge on several.

```bash
phlo kafka status
phlo kafka topics
```
