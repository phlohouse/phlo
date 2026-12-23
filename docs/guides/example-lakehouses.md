# Example lakehouses

These are complete projects you can run and read. Most come with their own sample data, so you do not need accounts or passwords.

They use the version of Phlo that is in the same repository, so download the whole repository and run them where they are. Copying one folder out does not work:

```bash
git clone https://github.com/phlohouse/phlo
cd phlo/examples/lakehouses/ecommerce-replication
```

Then follow the README in that folder. Each example has its own commands.

## Choose an example

| Example | Look at it for | What it does |
| --- | --- | --- |
| [Retail Files](../../examples/lakehouses/retail-files/README.md) | A first complete example | Loads files and builds tables from them |
| [Source to report](../../examples/lakehouses/source-to-report/README.md) | Going from source to report | Two pipelines, air quality and YouTube, each ending in a report |
| [E-commerce Replication](../../examples/lakehouses/ecommerce-replication/README.md) | Loading from a database | Copies tables from PostgreSQL, checks them and builds dbt models |
| [SaaS Product Analytics](../../examples/lakehouses/saas-product-analytics/README.md) | Loading from an API | Reads an API page by page, handles new columns and groups events into sessions |
| [Customer 360](../../examples/lakehouses/customer360/README.md) | Combining several sources | Matches the same customer across sales, support and marketing |
| [Customer 360 transform migration](../../examples/lakehouses/customer360-transform/README.md) | Moving from dbt to Phlo Transform | The same project with both, so you can switch and compare |
| [IoT Telemetry](../../examples/lakehouses/iot-telemetry/README.md) | Sensor data | Cleans compressed readings, sums them up and publishes the result |
| [Delta Portability](../../examples/lakehouses/delta-portability/README.md) | Delta Lake instead of Iceberg | A sensor pipeline that stores Delta tables |
| [ClickHouse Ops](../../examples/lakehouses/clickhouse-ops/README.md) | ClickHouse | Stores access logs and events in ClickHouse and reports on them |
| [Logistics Control Tower](../../examples/lakehouses/logistics-control-tower/README.md) | Mixed sources | Combines a database, an API and files into one set of shipment tables |
| [Market Data and FX](../../examples/lakehouses/market-data-fx/README.md) | Several APIs | Loads share prices and exchange rates |
| [Public Data Research](../../examples/lakehouses/public-data-research/README.md) | Public data | Loads several public-style APIs for research |
| [Healthcare Claims](../../examples/lakehouses/healthcare-claims/README.md) | Personal data | Healthcare claims with privacy rules and checks |
| [Federated Domains](../../examples/lakehouses/federated-domains/README.md) | Several teams | Keeps three teams' dbt projects in one Phlo project |
| [Mission Control](../../examples/lakehouses/mission-control/README.md) | Observatory | Uploads a CSV, reviews it and tries a model before it goes live |
| [Polaris Streaming](../../examples/lakehouses/polaris-streaming/README.md) | Streaming | Reads from Kafka, with the Polaris catalog |
| [WAP Failure Lab](../../examples/lakehouses/wap-failure-lab/README.md) | What happens when things fail | Breaks publishing on purpose, so you can see how it recovers |

For a program or a coding agent, [`catalog.json`](../../examples/lakehouses/catalog.json) lists the same examples.
