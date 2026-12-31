# Open it from anywhere

This chapter is extra. The shop works without it. Unlike the other chapters, it needs two accounts on the internet.

In the last chapter, a colleague could read the tables only on the machine that has them. The tables are files in the project's folder, so nobody can open them from another computer. That is a problem when a colleague in another office wants to write their own SQL, or when you want to look something up on a laptop that does not have the project.

In this chapter you move the tables to two services that can be reached from anywhere, and you query them in a web browser. At the end you decide whether to bring everything back or to leave it there.

![phlo runs on your computer. It writes the tables' files to a bucket at Cloudflare R2, and the list of tables to MotherDuck. A colleague opens MotherDuck in a browser. MotherDuck looks the tables up in its list and reads their files from the bucket.](../images/shop-in-the-cloud.svg)

A table in this project has two parts:

- **The files** hold the rows. They go to a *bucket*, a folder on the internet that programs read and write with a key. You use [Cloudflare R2](https://developers.cloudflare.com/r2/).
- **The catalogue** is a small database. It lists the tables, their columns, and which files belong to each. It goes to [MotherDuck](https://motherduck.com), which runs DuckDB for you and has a web page for SQL.

You need an account at both. Each has a free plan that is much larger than this shop. Cloudflare asks for a payment card before you can use R2.

Do the steps on your own computer. If you followed chapter 5, do not commit the changes yet. Step 8 says when to commit, and what to do on the server.

## 1. See where the tables are now

Look it up:

```bash
uv run phlo storage show
```

The list has the size of every table. Below that it says where they are:

```text
  Table files   .phlo/ducklake/data/
  Catalogue     .phlo/ducklake/catalog.sqlite
```

The *catalogue* is a file next to the folder of the tables.

Then ask for the revenue, to compare with later. Write down the number:

```bash
uv run phlo semantic query --metric revenue
```

Moving the tables must not change this number.

## 2. Make a bucket

1. Open [R2 in the Cloudflare dashboard](https://dash.cloudflare.com/?to=/:account/r2/overview) and create a bucket. Here it is called `my-shop`.
2. Open the bucket's settings and copy the address under **S3 API**. It looks like `https://ACCOUNT_ID.r2.cloudflarestorage.com/my-shop`.
3. Go back to the overview of R2, select **Manage API tokens** and create a token. Choose the permission **Object Read & Write**, and give the token access to this bucket only.

Cloudflare now shows an *access key ID* and a *secret access key*. It shows them only once, so leave that page open until you have finished step 3. Anyone who has both keys can open your bucket, so treat them like a password.

## 3. Move the files

This command asks for the address and the two keys. Nothing appears on the screen while you type or paste the keys:

```bash
uv run phlo storage use r2
```

The end of it looks like this:

```text
✓ The tables' files are in s3://my-shop/shop/ at https://ACCOUNT_ID.r2.cloudflarestorage.com now

  Checked     Read 11 tables there
  Old files   Still in .phlo/ducklake/data/. Delete them when you no longer want them
```

phlo tests the bucket with your keys before it asks whether to go on. After your yes, it copies the files. Then it stops everything that writes to the tables, copies the files that are new, and reads every table from the bucket. Only then does it change the settings. If something fails, the tables stay where they were.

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

Your project still has the private copies of the tables that `phlo try` made in the chapters before. phlo keeps each for a week, and they cannot move. Delete them:

```bash
uv run phlo try discard --all --yes
```

The next command asks for the token. Then it tells you what MotherDuck will get, and asks whether to go on:

```bash
uv run phlo storage use motherduck
```

The end of it looks like this:

```text
✓ The catalogue is now in the MotherDuck database shop

  Checked   Read 11 tables there
  Old one   Still in .phlo/ducklake/catalog.sqlite. Nothing uses it any more
```

MotherDuck also got the keys of the bucket, because it needs them to read the files.

Look where everything is now:

```bash
uv run phlo storage show
```

```text
  Table files   s3://my-shop/shop/ at https://ACCOUNT_ID.r2.cloudflarestorage.com
  Catalogue     the MotherDuck database shop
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

If MotherDuck says that `shop` does not exist, run `attach 'md:shop'` once and try again.

Your numbers are a little different, and another city can be third, because you also loaded the orders of your own yesterday. Compare them with the answer that the API gave you in chapter 6.

phlo had no part in this answer. MotherDuck found the table in the catalogue and read its files from the bucket. So the query works from any computer, even when yours is off.

## 6. Load another day

Everything else stays as it was. Make one more day and load it:

```bash
uv run python shop.py trade 2025-03-21
uv run phlo run --select "*" --partition 2025-03-21
```

This takes a minute or two, where it took seconds before. For each table, phlo asks MotherDuck several times what is there and what changed, and every question travels over the internet. In our test, a day took 90 to 150 seconds instead of 20, and a query took 3 to 8 seconds longer. The extra time depends much more on how many tables you have than on how big they are.

Then run the query of step 5 in MotherDuck again. The new day is in it. Nobody had to send a file or copy a table.

## 7. Know who can open it

Before, someone needed your computer to read the tables. Now they need one of two things:

- **The keys of the bucket.** They open the files in that one bucket, because you chose only that bucket in step 2.
- **The MotherDuck token.** It opens everything in your MotherDuck account, and it can change it.

phlo keeps both with the project's secrets, and not in `phlo.yaml`. Do not give them to a colleague.

MotherDuck can *share* a database with other people. They sign in with an account of their own, and they can read it but not change it. A share of `shop` would give them every table, also the ones with customers in them. The advice from chapter 6 still holds, so share only what is meant for others. Run this in MotherDuck, to put that one table in a database of its own:

```sql
create database shop_for_others;
create table shop_for_others.daily_sales as
from shop.gold.daily_sales
```

Then share `shop_for_others`. MotherDuck's guide [shows how](https://motherduck.com/docs/key-tasks/sharing-data/sharing-overview/). It is a copy, so make it again when they need newer numbers.

## 8. Stay, or go back

Stay if others need the tables, or if you want them on several computers. Go back if you are the only one who uses them. Then a load takes seconds again, and it works without the internet.

### Stay

From now on you must protect the tables yourself, because `phlo backup` does not copy a bucket or a catalogue in MotherDuck. Make sure that you can load the data again from the shop, or keep a second copy of the bucket.

If you followed chapter 5, the server still uses tables of its own. It may have days that your computer does not have. Load those on your own computer first, as in chapter 4. Then let the server use the tables in the cloud. The settings are in `phlo.yaml`, and the keys are encrypted in `.phlo/secrets.sops.env`, so both go with the next version:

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

Look there with `uv run phlo storage show`. It names the bucket and MotherDuck. From now on both machines use the same tables, so let only the server load them. Stop the services on your own computer with `uv run phlo services stop`. You can still try a change on your own computer with `phlo try`, because that works on a copy.

### Go back

If you put `v3` on the server, go back there first, with `uv run phlo deploy --back`. The server then uses its own tables again. They do not have the days that it loaded in the meantime, so load those again.

On your own computer, bring the catalogue back first, then the files:

```bash
uv run phlo storage use motherduck --back
uv run phlo storage use here
```

The day that you loaded in step 6 comes along. Ask for the revenue once more, and it includes that day:

```bash
uv run phlo semantic query --metric revenue
```

phlo takes the keys out of MotherDuck. It does not delete the database there, nor the files in the bucket. Delete the databases `shop` and `shop_for_others` in MotherDuck, then the bucket in Cloudflare, and the two tokens.

[Keep the data in a bucket](../guides/run-a-puddle-or-pond.md#keep-the-data-in-a-bucket) has the steps for Amazon S3 and other storage, and [Share a lake between machines](../guides/run-a-puddle-or-pond.md#share-a-lake-between-machines) shows how to use a PostgreSQL database in place of MotherDuck.

## What you have now

- Tables that open in a browser, on any computer
- The files and the catalogue in two services, and you can move them out of either
- The same project: no model, check or schedule changed

That was the last chapter. [Where to go next](share-it-with-others.md#where-to-go-next) has ideas for a project of your own.
