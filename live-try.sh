# live.sh DIR : a whole project; R2_* and MD_TOKEN from the environment, or a local bucket and no MotherDuck
set -uo pipefail
D=$1; SRC="phlo[puddle,dbos,transform,dbt] @ git+https://github.com/phlohouse/phlo@${REF:-gwp/project-thread-9wnq44}"
rm -rf $D; mkdir -p $D; cd $D; N=mdtry${RANDOM}
t() { local s=$(date +%s%N); "$@"; local r=$?; echo "== $(( ($(date +%s%N)-s)/1000000 )) ms, rc $r: ${*:1:8}"; return $r; }
P="uv run -q phlo"
new() { uvx -q --python 3.12 --from "$SRC" phlo init $1 --stack puddle "${@:2}" >/tmp/init-$1.txt 2>&1; echo "init $1 rc $?"; }
bucket() { if [ -n "${R2_TEST_ACCOUNT_ID:-}" ]; then
 printf "$R2_TEST_ACCESS_KEY_ID\n$R2_TEST_SECRET_ACCESS_KEY\n" | $P storage use r2 --address https://$R2_TEST_ACCOUNT_ID.r2.cloudflarestorage.com/$R2_TEST_BUCKET --folder $1 --stdin --yes
else printf 'phlotest\nphlotest-secret-key\n' | $P storage use s3 --address s3://lake --folder $1 --region us-east-1 --endpoint http://127.0.0.1:9900 --stdin --yes; fi; }
duck() { [ -z "${MD_TOKEN:-}" ] && { echo no motherduck; return; }; printf "$MD_TOKEN\n" | t $P storage use motherduck --database $1 --stdin --yes "${@:2}"; }
Q='select count(*) n, round(sum(revenue),2) r from gold.daily_sales'
q() { t $P query --json "$Q" 2>&1 | tr -d '\n ' | grep -o '"rows.*\]\|"errors".*\|==.*'; echo; }
api() { python3 - "$@" <<'PY'
import json,sys,time,urllib.request as u
for path in sys.argv[1:]:
    body=None
    if path.startswith('POST '): _,path,body=path.split(' ',2)
    for port in (4000,):
        s=time.time()
        try:
            r=u.urlopen(u.Request(f'http://127.0.0.1:{port}{path}',data=body and body.encode(),headers={'content-type':'application/json'}),timeout=60); print(port,r.status,round(time.time()-s,2),path,r.read()[:300].decode(errors='replace').replace('\n',' '))
        except Exception as e: print(port,path,e,getattr(e,'read',lambda:b'')()[:300])
PY
}
shop() { new $N --template online-shop; cd $N
 rm -rf /tmp/ex; git -C "${CHECKOUT:-/home/user/phlo}" ls-files examples/online-shop | while read f; do g=${f#examples/online-shop/}; mkdir -p $(dirname $g); cp "${CHECKOUT:-/home/user/phlo}/$f" $g; done
 uv run -q python shop.py trouble new-column 2025-03-09 | tail -1
 t $P materialize --select '*' --partition 2025-03-09 >/tmp/m1.txt 2>&1; tail -2 /tmp/m1.txt
 q; bucket $N; duck $N; $P storage show | tail -6; q
 t $P services add observatory 2>&1 | tail -5; t $P services start 2>&1 | tail -12
 api '/api/v1/tables?env=sandbox' '/api/v1/query/catalog?env=sandbox' '/api/v1/tables/about?env=sandbox&table=raw.orders'
 uv run -q python shop.py trade 2025-03-10 2025-03-10 | tail -1; t $P materialize --select '*' --partition 2025-03-10 >/tmp/m2.txt 2>&1; tail -9 /tmp/m2.txt; q
 t $P semantic query --metric revenue | tail -3; t $P connect duckdb 2>&1 | head -30
 t $P storage tidy raw.orders 2>&1 | tail -5; t $P try run daily_sales 2>&1 | tail -15
 t $P backup create 2>&1 | tail -12; api /api/v1/tables
 [ -n "${MD_TOKEN:-}" ] && { duck $N --keep-keys; t $P storage use motherduck --back --yes; $P storage show | tail -6; q; }
 $P services stop 2>&1 | tail -2
 [ -n "${MD_TOKEN:-}" ] && { echo token in; grep -rlF "$MD_TOKEN" . | head; }; cd ..; }
models() { new ${N}b --transform dbt; cd ${N}b; ls; find workflows -type f | head -30; bucket ${N}b; duck ${N}b
 mkdir -p data; printf 'id,amount\n1,5\n2,7\n' > data/a.csv
 M=workflows/transforms/dbt; mkdir -p $M/models/silver
 printf 'name: my_lakehouse\nversion: 1.0.0\nconfig-version: 2\nprofile: phlo\nmodel-paths: ["models"]\nmodels:\n  my_lakehouse:\n    +materialized: table\n' > $M/dbt_project.yml
 echo "select 1 as id, 5 as amount union all select 2, 7" > $M/models/silver/things.sql
 t $P materialize things 2>&1 | tail -25; cat $M/profiles/profiles.yml; $P query --tables | tail
 t $P query --json 'select * from raw.things'
 [ -n "${MD_TOKEN:-}" ] && t $P storage use motherduck --back --yes; cd ..; }
( shop ) > shop.txt 2>&1 & ( models ) > models.txt 2>&1 & wait
echo "######## shop"; cat shop.txt; echo "######## dbt"; cat models.txt; echo $N > name
