import duckdb, os, time, uuid, sys, sqlite3, threading
sys.stdout.reconfigure(line_buffering=True)
TOK=os.environ["MOTHERDUCK_TEST_TOKEN"]; ACC=os.environ["R2_TEST_ACCOUNT_ID"]; KID=os.environ["R2_TEST_ACCESS_KEY_ID"]; SEC=os.environ["R2_TEST_SECRET_ACCESS_KEY"]
os.environ.pop("motherduck_token",None)
BUCKET="phlo-test"; U=uuid.uuid4().hex[:8]; HOST=f"{ACC}.r2.cloudflarestorage.com"
EXT=os.path.expanduser("~/.duckdb/extensions")
def con(token=True, exts=("ducklake","motherduck","httpfs","sqlite")):
    c=duckdb.connect(config={"extension_directory":EXT,"secret_directory":"/dev/null/no","TimeZone":"UTC"})
    for e in exts:
        c.install_extension(e); c.load_extension(e)
    if token: c.execute(f"SET motherduck_token='{TOK}'")
    return c
def run(c,label,sql,show=True,quiet=False):
    t=time.time()
    try:
        r=c.execute(sql).fetchall(); d=time.time()-t
        if not quiet: print(f"OK   [{label}] {d:.2f}s", str(r)[:900] if show else "")
        return r
    except Exception as e:
        print(f"FAIL [{label}] {time.time()-t:.2f}s {type(e).__name__}: {str(e)[:500]}".replace("\n"," "))
def s3secret(c,scope): run(c,"local secret",f"CREATE OR REPLACE TEMPORARY SECRET r (TYPE s3, KEY_ID '{KID}', SECRET '{SEC}', ENDPOINT '{HOST}', REGION 'auto', URL_STYLE 'path', SCOPE '{scope}')",False)
def sec(t): print(f"\n##### {t}")
def section(f):
    sec(f.__name__+": "+(f.__doc__ or ""))
    try: f()
    except Exception as e: print("CRASH",type(e).__name__,str(e)[:400])
A=f"probe_{U}"; P=f"plain_{U}"
DA=f"s3://{BUCKET}/{U}/a/"; DP=f"s3://{BUCKET}/{U}/p/"
def attach(c,target,data,extra="",alias="lake"): return run(c,f"attach {target.split('_')[0]}",f"ATTACH '{target}' AS {alias} (DATA_PATH '{data}', OVERRIDE_DATA_PATH true{extra})")

def local_lake():
    "a phlo-like lake with a sqlite catalogue, files copied to the target place by writing there"
    c=con(False); s3secret(c,f"s3://{BUCKET}/{U}/")
    attach(c,"ducklake:sqlite:/tmp/probe_cat.sqlite",DA)
    for s in ["CREATE SCHEMA lake.raw","CREATE TABLE lake.raw.orders AS SELECT range AS id, 'n'||range AS name FROM range(5000)","INSERT INTO lake.raw.orders SELECT range, 'm' FROM range(5000,9000)","DELETE FROM lake.raw.orders WHERE id<10","CREATE TABLE lake.raw.small AS SELECT 1 AS x","COMMENT ON TABLE lake.raw.small IS 'tiny'","CREATE VIEW lake.raw.v AS SELECT * FROM lake.raw.small"]: run(c,s[:45],s,False)
    run(c,"snapshots","SELECT count(*) FROM lake.snapshots()")
    run(c,"version","SELECT * FROM __ducklake_metadata_lake.ducklake_metadata")
    run(c,"sqlite tables","SELECT table_name, estimated_size, column_count FROM duckdb_tables() WHERE database_name='__ducklake_metadata_lake' ORDER BY 1")

def native_create():
    "MotherDuck's own DuckLake database on our bucket"
    c=con(); run(c,"attach md","ATTACH 'md:'"); run(c,"version","SELECT version(), md_version()") ; run(c,"dbs","SHOW DATABASES")
    run(c,"md secret",f"CREATE OR REPLACE SECRET r2_{U} IN MOTHERDUCK (TYPE s3, KEY_ID '{KID}', SECRET '{SEC}', ENDPOINT '{HOST}', REGION 'auto', URL_STYLE 'path', SCOPE 's3://{BUCKET}/{U}/')",False)
    run(c,"create db",f"CREATE DATABASE {A} (TYPE DUCKLAKE, DATA_PATH '{DA}')")
    run(c,"server write",f"CREATE TABLE {A}.main.t AS SELECT range AS id FROM range(20000)")
    run(c,"server read",f"SELECT count(*) FROM {A}.main.t")
    run(c,"dbs","SELECT database_name,type FROM duckdb_databases()")

def native_own_compute():
    "write to it with our own DuckDB"
    c=con(); s3secret(c,f"s3://{BUCKET}/{U}/")
    attach(c,f"ducklake:md:__ducklake_metadata_{A}",DA); run(c,"dbs after attach","SELECT database_name,type FROM duckdb_databases()")
    run(c,"schema","CREATE SCHEMA lake.raw"); run(c,"create","CREATE TABLE lake.raw.own AS SELECT range AS id FROM range(3000)"); run(c,"insert","INSERT INTO lake.raw.own SELECT 1"); run(c,"delete","DELETE FROM lake.raw.own WHERE id=5"); run(c,"read","SELECT count(*) FROM lake.raw.own")
    run(c,"msg","BEGIN"); run(c,"msg2","CALL lake.set_commit_message('me','note', extra_info => '{}')"); run(c,"ins","INSERT INTO lake.raw.own SELECT 2"); run(c,"commit","COMMIT")
    run(c,"meta read","SELECT * FROM __ducklake_metadata_lake.ducklake_metadata")
    run(c,"meta tables","SELECT schema_name, table_name, column_count FROM duckdb_tables() WHERE database_name='__ducklake_metadata_lake' ORDER BY 2")
    run(c,"meta write","CREATE TABLE __ducklake_metadata_lake.phlo_note AS SELECT 1 AS x"); run(c,"meta insert","INSERT INTO __ducklake_metadata_lake.phlo_note SELECT 2")
    run(c,"meta drop","DROP TABLE __ducklake_metadata_lake.phlo_note")
    run(c,"redacted","SELECT value FROM duckdb_settings() WHERE name='motherduck_token'")

def direct_metadata():
    "the catalogue database itself: may it be written?"
    c=con(); run(c,"attach meta",f"ATTACH 'md:__ducklake_metadata_{A}' AS m")
    run(c,"rows","SELECT count(*) FROM m.ducklake_snapshot"); run(c,"create","CREATE TABLE m.main.x AS SELECT 1 AS a"); run(c,"update","UPDATE m.ducklake_metadata SET value=value WHERE key='data_path'"); run(c,"drop","DROP TABLE m.main.x")

def import_native():
    "put the sqlite catalogue in place of the native one"
    c=con(); run(c,"attach meta",f"ATTACH 'md:__ducklake_metadata_{A}' AS m"); run(c,"attach sqlite","ATTACH '/tmp/probe_cat.sqlite' AS s (TYPE sqlite, READ_ONLY)")
    names=[r[0] for r in c.execute("SELECT table_name FROM duckdb_tables() WHERE database_name='s'").fetchall()]
    have={r[0]:r[1] for r in c.execute("SELECT table_name, schema_name FROM duckdb_tables() WHERE database_name='m'").fetchall()}
    print("only in sqlite",sorted(set(names)-set(have)),"only in md",sorted(set(have)-set(names)), set(have.values()))
    t=time.time(); run(c,"begin","BEGIN"); bad=0
    for n in names:
        if n not in have:
            if run(c,f"create {n}",f"CREATE TABLE m.main.{n} AS SELECT * FROM s.{n}") is None: bad=1;break
            continue
        if run(c,f"del {n}",f"DELETE FROM m.{have[n]}.{n}",quiet=True) is None: bad=1; break
        if run(c,f"ins {n}",f"INSERT INTO m.{have[n]}.{n} BY NAME SELECT * FROM s.{n}",quiet=True) is None: bad=1; break
    run(c,"commit","ROLLBACK" if bad else "COMMIT"); print("import took",round(time.time()-t,1),"bad",bad)
    if bad: return
    d=con(); s3secret(d,f"s3://{BUCKET}/{U}/"); attach(d,f"ducklake:md:__ducklake_metadata_{A}",DA)
    run(d,"own read","SELECT count(*) FROM lake.raw.orders"); run(d,"history","SELECT count(*) FROM lake.raw.orders AT (VERSION => 2)"); run(d,"snaps","SELECT count(*) FROM lake.snapshots()"); run(d,"write after","INSERT INTO lake.raw.orders SELECT 99999,'z'"); run(d,"new table","CREATE TABLE lake.raw.after AS SELECT 1 AS a"); run(d,"view","SELECT * FROM lake.raw.v")
    e=con(); run(e,"attach md","ATTACH 'md:'"); run(e,"server sees",f"SELECT table_schema, table_name, table_type FROM information_schema.tables WHERE table_catalog='{A}'"); run(e,"server read",f"SELECT count(*) FROM {A}.raw.orders"); run(e,"server small",f"SELECT * FROM {A}.raw.small"); run(e,"server view",f"SELECT * FROM {A}.raw.v")

def plain():
    "an ordinary MotherDuck database as the catalogue"
    c=con(); run(c,"attach md","ATTACH 'md:'"); run(c,"create",f"CREATE DATABASE {P}")
    c=con(); s3secret(c,f"s3://{BUCKET}/{U}/"); attach(c,f"ducklake:md:{P}",DP); run(c,"table","CREATE TABLE lake.main.t AS SELECT range AS id FROM range(3000)"); run(c,"read","SELECT count(*) FROM lake.main.t")
    c=con(); s3secret(c,f"s3://{BUCKET}/{U}/"); attach(c,f"ducklake:md:{P}",DP,", READ_ONLY"); run(c,"read ro","SELECT count(*) FROM lake.main.t")
    c=con(); s3secret(c,f"s3://{BUCKET}/{U}/"); attach(c,f"ducklake:md:{P}",DP,", METADATA_SCHEMA 'other'"); run(c,"schema option","SELECT DISTINCT schema_name FROM duckdb_tables() WHERE database_name='__ducklake_metadata_lake'")
    c=con(); s3secret(c,f"s3://{BUCKET}/{U}/"); attach(c,f"ducklake:md:missing_{U}",DP)

def concurrent():
    "writers at once, each with its own connection"
    for label,sql in (("append","INSERT INTO lake.raw.own SELECT {i}"),("delete","DELETE FROM lake.raw.own WHERE id={i}"),("create","CREATE TABLE lake.raw.c{i} AS SELECT 1 AS a")):
        d=con(); s3secret(d,f"s3://{BUCKET}/{U}/"); attach(d,f"ducklake:md:{P}",DP); run(d,"prep","CREATE SCHEMA IF NOT EXISTS lake.raw"); run(d,"prep","CREATE TABLE IF NOT EXISTS lake.raw.own AS SELECT range AS id FROM range(1000)")
        cs=[]
        for i in range(4):
            c=con(); s3secret(c,f"s3://{BUCKET}/{U}/"); attach(c,f"ducklake:md:{P}",DP); cs.append(c)
        ts=[threading.Thread(target=run,args=(c,f"{label} {i}",sql.format(i=i+10))) for i,c in enumerate(cs)]
        [t.start() for t in ts]; [t.join() for t in ts]

def reuse():
    "detach and attach again in one engine, and a wrong token"
    c=con(); s3secret(c,f"s3://{BUCKET}/{U}/")
    for i in range(3): attach(c,f"ducklake:md:{P}",DP); run(c,"read","SELECT count(*) FROM lake.main.t"); run(c,"dbs","SELECT list(database_name) FROM duckdb_databases()"); run(c,"detach","DETACH lake"); run(c,"left","SELECT list(database_name) FROM duckdb_databases()")
    c=con(False); c.execute("SET motherduck_token='nope'"); attach(c,f"ducklake:md:{P}",DP)

def cleanup():
    c=con(); run(c,"attach md","ATTACH 'md:'")
    for db in (A,P): run(c,f"drop {db}",f"DROP DATABASE IF EXISTS {db} CASCADE")
    run(c,"drop secret",f"DROP SECRET IF EXISTS r2_{U}"); run(c,"left","SHOW DATABASES")
    from minio import Minio
    m=Minio(HOST,access_key=KID,secret_key=SEC,region="auto"); n=0
    for o in m.list_objects(BUCKET,prefix=U,recursive=True): m.remove_object(BUCKET,o.object_name); n+=1
    print("removed",n)
try:
    for f in (local_lake,native_create,native_own_compute,direct_metadata,import_native,plain,concurrent,reuse): section(f)
finally: section(cleanup)
