import os

import boto3
import duckdb

c = duckdb.connect()
c.execute("INSTALL motherduck; LOAD motherduck")
c.execute("SET motherduck_token='" + os.environ["MD_TOKEN"] + "'")
c.execute("ATTACH 'md:'")
print("all", c.execute("SHOW ALL DATABASES").fetchall())
for row in c.execute(
    "select name from md_information_schema.databases where name like 'mdtry%'"
).fetchall():
    print("drop", row)
    c.execute(f'DROP DATABASE "{row[0]}" CASCADE')
for (n,) in c.execute(
    "select name from duckdb_secrets() where storage='motherduck' and name like 'phlo_mdtry%'"
).fetchall():
    print("drop secret", n)
    c.execute(f'DROP SECRET "{n}" FROM motherduck')
print(
    "left",
    c.execute("select name from md_information_schema.databases").fetchall(),
    c.execute("select name from duckdb_secrets()").fetchall(),
)
s = boto3.client(
    "s3",
    endpoint_url=f"https://{os.environ['R2_TEST_ACCOUNT_ID']}.r2.cloudflarestorage.com",
    region_name="auto",
    aws_access_key_id=os.environ["R2_TEST_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["R2_TEST_SECRET_ACCESS_KEY"],
)
b = os.environ["R2_TEST_BUCKET"]
gone = 0
for page in s.get_paginator("list_objects_v2").paginate(Bucket=b, Prefix="mdtry"):
    for o in page.get("Contents", []):
        s.delete_object(Bucket=b, Key=o["Key"])
        gone += 1
print("files deleted", gone, "left", s.list_objects_v2(Bucket=b).get("KeyCount"))
