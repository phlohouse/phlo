# Fill a data catalogue

A data catalogue is a website where people can look up tables: what a table means, who owns it and where it comes from. Observatory's **Data** page does this for people who work in the project. Add a catalogue when many others need to find tables too, or when your company already uses one.

Phlo fills a catalogue for you, using what your code already says. It can fill either of two:

| | Phlo Catalog | OpenMetadata |
| --- | --- | --- |
| Good for | A light catalogue beside your lakehouse | Large needs, glossaries, or one you already run |
| Memory | About 250 MB | Several GB |
| Works on | Any project with Docker and PostgreSQL: a lake, or a pond in containers | A lake, because it reads the tables from Nessie |
| Address | `http://localhost:8085` | `http://localhost:8585` |

## Describe your tables first

A catalogue is only as good as what goes into it. Phlo sends what you wrote in the load or model, for example:

```python
@phlo.ingest.dlt(
    table_name="orders",
    unique_key="id",
    group="shop",
    owner="sales-team",
    pii={"email": "hash"},
)
def orders(partition_date: str):
    """Orders from the web shop, one row per order."""
    ...
```

The text in triple quotes below the function's name becomes the description. Phlo also sends the owner, which columns hold personal data, and what the table is built from.

## Phlo Catalog

Add it:

```bash
uv run phlo services add catalog
```

From then on, each run sends what it built. To send every table at once, for example right after adding the catalogue:

```bash
uv run phlo catalog sync
uv run phlo catalog status
```

You can repeat `sync` at any time. It does not overwrite what people wrote in the catalogue. A table that no longer exists stays listed until you run `sync` with `--prune`:

```bash
uv run phlo catalog sync --prune
```

People can add descriptions, owners, tags and terms on the website. To keep these in git, save them to a file:

```bash
uv run phlo catalog export-yaml -o catalogue.yaml
```

### Use one that runs elsewhere

If your Phlo Catalog runs somewhere else, give its address in `phlo.yaml` and store its token:

```yaml
env:
  PHLO_CATALOG_URL: https://catalogue.example.com
```

```bash
uv run phlo secrets set PHLO_CATALOG_INGEST_TOKEN
```

## OpenMetadata

Add it. The first start takes several minutes:

```bash
uv run phlo services add openmetadata
uv run phlo openmetadata health
```

Sign in as `admin`. This command shows the password that Phlo created:

```bash
uv run phlo secrets get OPENMETADATA_PASSWORD
```

Then send the tables, with the descriptions of your dbt models:

```bash
uv run phlo openmetadata sync
```

To send only one schema, add `--include-namespace gold`. To leave one out, add `--exclude-namespace raw`. You can repeat either option. `--no-dbt` leaves out the dbt models. After this first `sync`, each run sends lineage and check results by itself.

To use an OpenMetadata that you already run, set `OPENMETADATA_HOST`, `OPENMETADATA_PORT` and `OPENMETADATA_USERNAME` under `env:` in `phlo.yaml`, and store `OPENMETADATA_PASSWORD` as a secret.

## If it stays empty

| What you see | What to do |
| --- | --- |
| `phlo-catalog does not answer` | Run `uv run phlo services status`. |
| The answer is `401` | The token is wrong. Store it again. |
| A table has no description | Write one below the function's name, or in the dbt model's YAML file, and run `sync` again. |

## Related

- [Govern a dataset](govern-a-dataset.md) to say who owns a table and who uses it
- [Ask phlo](ask-phlo.md), which can draft descriptions for you
