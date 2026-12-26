# Open it from anywhere

This chapter is extra. The shop works without it, and unlike the others it needs two accounts on the internet.

In the last chapter a colleague could only read the tables on the machine that has them. The tables are files in the project's folder, so nobody else can open them. That is a problem when a colleague in another office wants to write their own SQL, or when you want to look something up on a laptop that does not have the project.

In this chapter you move the tables to two services that can be reached from anywhere, and you query them in a web browser. At the end you bring everything back, or you leave it there.

![Phlo runs on your computer. It writes the tables' files to a bucket at Cloudflare R2, and the list of tables to MotherDuck. A colleague opens MotherDuck in a browser. MotherDuck looks the tables up in its list and reads their files from the bucket.](../images/shop-in-the-cloud.svg)

A table in this project has two parts:

- **The files** hold the rows. They go to a *bucket*, a folder on the internet that programs read and write with a key. You use [Cloudflare R2](https://developers.cloudflare.com/r2/).
- **The catalogue** is a small database. It lists the tables, their columns, and which files belong to each. It goes to [MotherDuck](https://motherduck.com), which runs DuckDB for you and has a web page for SQL.

You need an account at both. Each has a free plan that is much larger than this shop. Cloudflare asks for a payment card before you can use R2.

Do the steps on your own computer. If you followed chapter 5, do not commit the changes yet. Step 8 says what to do on the server.

## 1. See where the tables are now

Ask Phlo:

```bash
uv run phlo storage show
```

The list ends with the disk space of the project. Above that it says where the tables are:

```text
The files of the tables are in .phlo/ducklake/data/
Their catalogue is in .phlo/ducklake/catalog.sqlite
```

Then ask for a number to compare with later. Write down what you get:

```bash
uv run phlo semantic query --metric revenue
```

The move must not change it.

## 2. Make a bucket

1. Open [R2 in the Cloudflare dashboard](https://dash.cloudflare.com/?to=/:account/r2/overview) and create a bucket. Here it is called `my-shop`.
2. Open the bucket's settings and copy the address under **S3 API**. It looks like `https://ACCOUNT_ID.r2.cloudflarestorage.com/my-shop`.
3. Go back to the overview of R2, select **Manage API tokens** and create a token. Choose **Object Read & Write**, and only this bucket.

Cloudflare now shows an *access key ID* and a *secret access key*. Leave that page open, because it shows them only once. Together they open your bucket, so treat them like a password.

## 3. Move the files

This command asks for the address and the two keys. The keys do not appear while you type or paste them:

```bash
uv run phlo storage use r2
```

The end of it looks like this:

```text
The tables' files are in s3://my-shop/shop/ at https://ACCOUNT_ID.r2.cloudflarestorage.com now: 11 tables read. The old files are still in .phlo/ducklake/data/. Delete them when you no longer want them.
```

Phlo first tests the bucket with your keys. Then it asks whether to go on. It copies the files, stops what writes tables, copies what is new, and reads every table from the bucket. Only then does it change the settings. If something fails, the tables stay where they were.

Keep the old files for now. You need them only if something is wrong, and they are small.

Ask for the revenue again:

```bash
uv run phlo semantic query --metric revenue
```

You get the same number. This time the rows came from the bucket.

If you look at the bucket in Cloudflare, you see folders with Parquet files. A colleague cannot do much with those. The names of the tables, and which files are still in use, are in the catalogue, and that is still on your computer. So move the catalogue as well.

## 4. Move the catalogue

1. In MotherDuck, open [the access tokens](https://app.motherduck.com/settings/tokens).
2. Create a token of the type **Read/Write**, and copy it.

This command asks for the token:

```bash
uv run phlo storage use motherduck
```

The end of it looks like this:

```text
The catalogue is now in the MotherDuck database shop: 11 tables read. What was in .phlo/ducklake/catalog.sqlite is still there, and nothing uses it any more.
```

Before it starts, it says what MotherDuck gets and asks whether to go on. MotherDuck also gets the keys of the bucket, because it needs them to read the files.

Look where everything is now:

```bash
uv run phlo storage show
```

```text
The files of the tables are in s3://my-shop/shop/ at https://ACCOUNT_ID.r2.cloudflarestorage.com
Their catalogue is in the MotherDuck database shop
```

In Observatory, **Lakehouse** and then **Storage** says the same. You can also do both moves there, with **Move the files** and **Use MotherDuck**.

## 5. Ask a question in the browser

Open [MotherDuck](https://app.motherduck.com). The list of databases has `shop`, with the schemas and tables you made. Run this there, in a new cell:

```sql
select city, sum(revenue) as revenue
from shop.gold.daily_sales
group by city
order by revenue desc
limit 3
```

```text
city     revenue
Leeds    3008.00
Bristol  2949.50
York     2862.50
```

Your numbers are a little different, for the reason you know from chapter 6. Compare them with what the API gave you there.

Phlo did not answer this. MotherDuck found the table in the catalogue and read its files from the bucket. It works from any computer, also when yours is off.

## 6. Load another day

Everything else stays as it was. Make one more day and load it:

```bash
uv run python shop.py trade 2025-03-21
uv run phlo materialize --select "*" --partition 2025-03-21
```

This takes a few minutes, where it took seconds before. For each table, Phlo asks MotherDuck several times what is there and what changed, and every question travels over the internet. In our test, a day took 90 to 150 seconds instead of 20, and a query took 5 to 8 seconds longer. The time depends on the number of tables much more than on their size.

Then run the query of step 5 in MotherDuck again. The new day is in it. Nobody had to send a file or copy a table.

## 7. Know who can open it

Before, someone needed your computer to read the tables. Now they need one of two things:

- **The keys of the bucket.** They open the files in that one bucket, because you chose only that bucket in step 2.
- **The MotherDuck token.** It opens everything in your MotherDuck account, and it can change it.

Phlo keeps both with the project's secrets, and not in `phlo.yaml`. Do not give them to a colleague. Someone who should only read gets an account of their own at MotherDuck, and you [share the database](https://motherduck.com/docs/key-tasks/sharing-data/sharing-overview/) with it. A share can be read and not changed.

A share gives them every table, unless you choose. The advice from chapter 6 still holds: share `gold.daily_sales`, not the tables with customers in them.

## 8. Stay, or go back

Stay if others need the tables, or if you want them on several computers. Go back if you are the only one who uses them. Then a load takes seconds again, and it works without the internet.

### Stay

Protect the tables yourself. `phlo backup` copies neither the bucket nor a catalogue in MotherDuck. Make sure that you can load the data again from the shop, or keep a second copy of the bucket.

If you followed chapter 5, the server still uses tables of its own. Load what it has and you do not, and then let it use these. The settings are in `phlo.yaml`, and the keys are encrypted in `.phlo/secrets.sops.env`, so both go with the next version:

```bash
git add -A
git commit -m "Keep the tables where others can open them"
git tag v3
git push origin HEAD v3
```

On the server, put it live:

```bash
sudo -iu phlo
cd /srv/shop
git fetch --tags
uv run phlo deploy v3
```

Look there with `uv run phlo storage show`. It names the bucket and MotherDuck. From now on both machines use the same tables, so let only the server load them. Stop the services on your own computer with `uv run phlo services stop`. You can still try a change there with `phlo try`, because that works on a copy.

### Go back

Bring the catalogue back first, then the files:

```bash
uv run phlo storage use motherduck --back
uv run phlo storage use here
```

The day that you loaded in step 6 comes along. Ask for the revenue once more, and it includes that day:

```bash
uv run phlo semantic query --metric revenue
```

Phlo takes the keys out of MotherDuck. It does not delete the database there, nor the files in the bucket. Delete the database `shop` in MotherDuck, then the bucket in Cloudflare, and the two tokens.

[Keep the data in a bucket](../guides/run-a-puddle-or-pond.md#keep-the-data-in-a-bucket) has the steps for Amazon S3 and other storage, and [Share a lake between machines](../guides/run-a-puddle-or-pond.md#share-a-lake-between-machines) shows how to use a PostgreSQL database in place of MotherDuck.

## What you have now

- Tables that open in a browser, on any computer
- The files and the list of tables in two places that you chose, each of which you can leave
- The same project: no model, check or schedule changed

That was the last chapter. [Where to go next](share-it-with-others.md#where-to-go-next) has ideas for a project of your own.
