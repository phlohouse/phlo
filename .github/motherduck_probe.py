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
    if token: c.execute(f"SET motherduck_token='{TOK}'"); c.execute("SET motherduck_attach_mode='single'")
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
    c=con(False,('ducklake','httpfs','sqlite')); s3secret(c,f"s3://{BUCKET}/{U}/")
    attach(c,"ducklake:sqlite:/tmp/probe_cat.sqlite",DA)
    for s in ["CREATE SCHEMA lake.raw","CREATE TABLE lake.raw.orders AS SELECT range AS id, 'n'||range AS name FROM range(5000)","INSERT INTO lake.raw.orders SELECT range, 'm' FROM range(5000,9000)","DELETE FROM lake.raw.orders WHERE id<10","CREATE TABLE lake.raw.small AS SELECT 1 AS x","COMMENT ON TABLE lake.raw.small IS 'tiny'","CREATE VIEW lake.raw.v AS SELECT * FROM lake.raw.small"]: run(c,s[:45],s,False)
    run(c,"typed","CREATE TABLE lake.raw.inl AS SELECT 1 AS i, TIMESTAMPTZ '2024-01-02 03:04:05+00' AS t, 1.10::DECIMAL(9,2) AS d, [1,2] AS l, 'x'::BLOB AS b")
    q="SELECT table_name, estimated_size FROM duckdb_tables() WHERE database_name='__ducklake_metadata_lake' AND table_name LIKE '%inlined%' ORDER BY 1"
    run(c,"inlined before",q); run(c,"flush","CALL ducklake_flush_inlined_data('lake')"); run(c,"inlined after",q)
    run(c,"snapshots","SELECT count(*) FROM lake.snapshots()")
    run(c,"version","SELECT * FROM __ducklake_metadata_lake.ducklake_metadata")
    run(c,"sqlite tables","SELECT table_name, estimated_size, column_count FROM duckdb_tables() WHERE database_name='__ducklake_metadata_lake' ORDER BY 1")


Q=f"ducklake:md:__ducklake_metadata_{A}"
def native_create():
    "own DuckLake database, without a secret first"
    c=con(); run(c,"attach md plain","ATTACH 'md:'"); run(c,"attach my_db","ATTACH 'md:my_db'"); run(c,"dbs","SELECT list(database_name) FROM duckdb_databases()")
    run(c,"create db without secret",f"CREATE DATABASE {A} (TYPE DUCKLAKE, DATA_PATH '{DA}')")
    run(c,"list all","SELECT * FROM md_information_schema.databases")
    run(c,"list all 2","FROM MD_ALL_DATABASES()")
    d=con(); s3secret(d,f"s3://{BUCKET}/{U}/"); attach(d,Q,DA); run(d,"dbs","SELECT list(database_name) FROM duckdb_databases()"); run(d,"w","CREATE SCHEMA lake.x"); run(d,"w","CREATE TABLE lake.x.t AS SELECT range AS id FROM range(3000)")
    run(d,"server read without secret",f"SELECT count(*) FROM {A}.x.t")
    d.close()
def server_secret():
    c=con(); run(c,"attach db",f"ATTACH 'md:{A}'")
    run(c,"no secret",f"SELECT count(*) FROM {A}.x.t")
    run(c,"md secret",f"CREATE OR REPLACE SECRET r2_{U} IN MOTHERDUCK (TYPE s3, KEY_ID '{KID}', SECRET '{SEC}', ENDPOINT '{HOST}', REGION 'auto', URL_STYLE 'path', SCOPE 's3://{BUCKET}/{U}/')",False)
    run(c,"with secret",f"SELECT count(*) FROM {A}.x.t")
def copies():
    "a second catalogue in a schema of the same database"
    c=con(); run(c,"attach meta",f"ATTACH 'md:__ducklake_metadata_{A}' AS m"); run(c,"schema","CREATE SCHEMA m.try_1")
    names=[r[0] for r in c.execute("SELECT table_name FROM duckdb_tables() WHERE database_name='m' AND schema_name='main' AND table_name LIKE 'ducklake_%'").fetchall()]
    t=time.time(); run(c,"b","BEGIN",quiet=True)
    for n in names: run(c,f"c {n}",f"CREATE TABLE m.try_1.{n} AS SELECT * FROM m.main.{n}",quiet=True)
    run(c,"commit","COMMIT"); print("copy took",round(time.time()-t,1),len(names))
    d=con(); s3secret(d,f"s3://{BUCKET}/{U}/"); attach(d,Q,DA,", METADATA_SCHEMA 'try_1'"); run(d,"read","SELECT count(*) FROM lake.raw.orders"); run(d,"write","DELETE FROM lake.raw.orders")
    e=con(); s3secret(e,f"s3://{BUCKET}/{U}/"); attach(e,Q,DA); run(e,"live unchanged","SELECT count(*) FROM lake.raw.orders"); run(c,"drop","DROP SCHEMA m.try_1 CASCADE")
def concurrent():
    "writers at once"
    for label,sql in (("append","INSERT INTO lake.x.t SELECT {i}"),("delete","DELETE FROM lake.x.t WHERE id={i}"),("create","CREATE TABLE lake.x.c{i} AS SELECT 1 AS a"),("schema","CREATE SCHEMA IF NOT EXISTS lake.same")):
        cs=[]
        for i in range(4):
            c=con(); s3secret(c,f"s3://{BUCKET}/{U}/"); attach(c,Q,DA); cs.append(c)
        ts=[threading.Thread(target=run,args=(c,f"{label} {i}",sql.format(i=i+10))) for i,c in enumerate(cs)]
        [t.start() for t in ts]; [t.join() for t in ts]
def reuse():
    "attach again in one engine; locked away; read only; wrong token"
    c=con(); s3secret(c,f"s3://{BUCKET}/{U}/"); st=dict(c.execute("SELECT name,value FROM duckdb_settings()").fetchall())
    for i in range(3):
        if i: run(c,"token again",f"SET motherduck_token='{TOK}'",False)
        attach(c,Q,DA); run(c,"read","SELECT count(*) FROM lake.x.t"); run(c,"detach","DETACH lake"); run(c,"left","SELECT list(database_name) FROM duckdb_databases()"); run(c,"left secrets","SELECT list(name) FROM duckdb_secrets()")
    now=dict(c.execute("SELECT name,value FROM duckdb_settings()").fetchall()); print("changed settings",{k:(st.get(k),v) for k,v in now.items() if st.get(k)!=v})
    c=con(); s3secret(c,f"s3://{BUCKET}/{U}/"); attach(c,Q,DA,", READ_ONLY"); run(c,"ro write","INSERT INTO lake.x.t SELECT 1")
    run(c,"allow",f"SET allowed_directories=['{DA}']"); run(c,"lock","SET enable_external_access=false"); run(c,"locked read","SELECT count(*) FROM lake.x.t"); run(c,"locked files","SELECT count(*) FROM lake.raw.orders"); run(c,"other db while locked","ATTACH 'md:my_db'"); run(c,"md functions while locked","FROM MD_ALL_DATABASES()"); run(c,"token seen","SELECT getenv('MOTHERDUCK_TEST_TOKEN') IS NULL, current_setting('motherduck_token')"); run(c,"print token","PRAGMA print_md_token")
    c=con(False,("ducklake","motherduck","httpfs")); c.execute("SET motherduck_token='nope'"); c.execute("SET motherduck_attach_mode='single'"); attach(c,Q,DA)
    c=con(); s3secret(c,f"s3://{BUCKET}/{U}/"); attach(c,f"ducklake:md:__ducklake_metadata_missing_{U}",DA)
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
    run(d,"own read","SELECT count(*) FROM lake.raw.orders"); run(d,"history","SELECT count(*) FROM lake.raw.orders AT (VERSION => 2)"); run(d,"snaps","SELECT count(*) FROM lake.snapshots()"); run(d,"write after","INSERT INTO lake.raw.orders SELECT 99999,'z'"); run(d,"new table","CREATE TABLE lake.raw.after AS SELECT 1 AS a"); run(d,"typed","SELECT * FROM lake.raw.inl"); run(d,"versions","SELECT * FROM __ducklake_metadata_lake.ducklake_metadata"); run(d,"view","SELECT * FROM lake.raw.v")
    e=con(); run(e,"attach md","ATTACH 'md:'"); run(e,"server sees",f"SELECT table_schema, table_name, table_type FROM information_schema.tables WHERE table_catalog='{A}'"); run(e,"server read",f"SELECT count(*) FROM {A}.raw.orders"); run(e,"server small",f"SELECT * FROM {A}.raw.small"); run(e,"server view",f"SELECT * FROM {A}.raw.v")

def cleanup():
    c=con(); run(c,"attach md","ATTACH 'md:my_db'")
    for db in (A,P): run(c,f"drop {db}",f"DROP DATABASE IF EXISTS {db} CASCADE")
    run(c,"drop secret",f"DROP SECRET IF EXISTS r2_{U}"); run(c,"left","SHOW DATABASES")
    from minio import Minio
    m=Minio(HOST,access_key=KID,secret_key=SEC,region="auto"); n=0
    for o in m.list_objects(BUCKET,prefix=U,recursive=True): m.remove_object(BUCKET,o.object_name); n+=1
    print("removed",n)
try:
    for f in (local_lake,native_create,server_secret,concurrent,import_native,copies,reuse): section(f)
finally: section(cleanup)
