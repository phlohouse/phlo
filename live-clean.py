import os, boto3, duckdb
c = duckdb.connect()
c.execute("INSTALL motherduck; LOAD motherduck")
c.execute("SET motherduck_token='" + os.environ["MD_TOKEN"] + "'")
c.execute("ATTACH 'md:'")
for (n,) in c.execute("select distinct database_name from duckdb_databases() where database_name like 'mdtry%'").fetchall():
    print("drop", n); c.execute(f'DROP DATABASE "{n}"')
print("left", c.execute("select database_name from duckdb_databases()").fetchall())
print("secrets", c.execute("select name, storage from duckdb_secrets()").fetchall())
s = boto3.client("s3", endpoint_url=f"https://{os.environ['R2_TEST_ACCOUNT_ID']}.r2.cloudflarestorage.com", region_name="auto", aws_access_key_id=os.environ["R2_TEST_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["R2_TEST_SECRET_ACCESS_KEY"])
b = os.environ["R2_TEST_BUCKET"]; gone = 0
for page in s.get_paginator("list_objects_v2").paginate(Bucket=b, Prefix="mdtry"):
    for o in page.get("Contents", []):
        s.delete_object(Bucket=b, Key=o["Key"]); gone += 1
print("files deleted", gone, "left", s.list_objects_v2(Bucket=b).get("KeyCount"))
