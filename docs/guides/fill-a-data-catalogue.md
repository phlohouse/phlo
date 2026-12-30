# Fill a data catalogue

A data catalogue is a place where people look up information about tables. It answers questions such as:

- Which table has our revenue in it?
- What does this column mean?
- Who do I ask about it?
- Where does the data come from, and did its last checks pass?

It does not hold the data in the tables, only information about each table. phlo fills it for you with what your code already says. People then add what only they know.

Observatory's **Tables** page already shows much of this to the people who build the tables. Add a catalogue when people from other teams need to find tables too, when you want to agree on what words such as "revenue" mean, or when your company already uses one.

## What it looks like

These pictures show phlo-catalog, one of the two catalogues phlo can fill. It holds the tables of the shop from the [course](../learn/index.md). You find it in Observatory on the **Catalogue** page, under **Data**.

### Find a table

Search for a word, and you get the tables that have it in their name, description, columns, tags or terms. A small typing mistake is fine: `ordrs` finds `orders`.

![A search for revenue finds two tables, daily_sales and fct_sales. The first has a description. Both passed their checks.](../images/observatory-catalogue-search.png)

`fct_sales` has no column called revenue. It is in the list because someone gave it the term Revenue from the glossary, which is described below.

### Read about it, and add what you know

Each table has a page. phlo fills in the columns, the owner named in your code, the last run, the checks, and the tables it is built from. People can add a description, owners, tags and terms:

![The page of daily_sales. The last run and the checks passed, and Finance is the owner in the code. People added a description, the owner priya, the tag morning-report and the term Revenue.](../images/observatory-catalogue-table.png)

A tag is a short label to find tables by. The owner in the code is who looks after the table in the project. The owners that people add are who else to ask.

| Tab | What it shows |
| --- | --- |
| **Overview** | What the table is, who owns it, and how its last run went |
| **Schema** | Its columns, and which of them hold personal data |
| **Lineage** | The tables it is built from, and the tables built from it |
| **History** | Who changed what in the catalogue, and when |

### Agree on what words mean

The **Glossary** tab lists words that your company uses, what each one means, and the tables that go with it. Each of these words is called a term. Add a term there, then choose it on a table's page.

![The glossary has the terms Order, Returned order and Revenue, each with its meaning. Revenue is chosen, and its two tables are listed below.](../images/observatory-catalogue-glossary.png)

When phlo sends a table again, what people wrote stays. It is only in the catalogue: the **Tables** page does not show it.

If your project has a sign-in, everyone who may see the lakehouse can look things up here. Changing something takes the role developer or admin.

## Choose one

phlo can fill either of two catalogues:

| | phlo-catalog | OpenMetadata |
| --- | --- | --- |
| What it is | A small service made for phlo, with its page in Observatory | A separate product with its own website, which can also read other databases |
| Good for | A light catalogue beside your lakehouse | A large company, or one that already runs it |
| Memory | About 250 MB | Several GB |
| Works on | Any project with Docker and PostgreSQL: a lake, or a pond in containers | A lake, because it reads the tables from Nessie |
| Where to open it | **Catalogue** in Observatory | `http://localhost:8585` |

## Describe your tables first

A catalogue is only as good as what goes into it. phlo sends what you wrote in the load or model, for example:

```python
@phlo.ingest.dlt(
    table_name="orders",
    unique_key="id",
    group="shop",
    owner="sales-team",
    pii={"email": "hash"},
)
def orders(partition_date: str):
    """Orders from the web shop."""
    ...
```

The text in triple quotes below the function's name becomes the description. phlo also sends the owner, which columns hold personal data, and what the table is built from.

## phlo-catalog

Add it:

```bash
uv run phlo services add catalog
```

Then open Observatory and choose **Data**, then **Catalogue**. The catalogue also has an address, `http://localhost:8085`, but it is only for programs. There is no page to look at there.

From then on, each run sends what it built. To send every table at once, for example right after adding the catalogue:

```bash
uv run phlo catalog sync
uv run phlo catalog status
```

You can repeat `sync` at any time. It does not overwrite what people wrote in the catalogue. A table that no longer exists stays listed until you run `sync` with `--prune`:

```bash
uv run phlo catalog sync --prune
```

To keep what people wrote in git, save it to a file:

```bash
uv run phlo catalog export-yaml -o catalogue.yaml
```

### Use one that runs elsewhere

If your phlo-catalog runs somewhere else, give its address in `phlo.yaml` and store its token:

```yaml
env:
  PHLO_CATALOG_URL: https://catalog.example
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

Sign in as `admin@open-metadata.org`. This command shows the password that phlo created:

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

- [Govern a data product](govern-a-data-product.md) to say who owns a table and who uses it
- [Flo, the AI helper](ask-flo.md), which can draft descriptions for you
