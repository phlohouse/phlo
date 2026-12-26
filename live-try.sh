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

prof() { uvx -q py-spy record --idle -s -r 25 -f raw -o /tmp/$1.raw -- .venv/bin/python -m phlo.cli.main "${@:2}" >/tmp/$1.txt 2>&1; tail -2 /tmp/$1.txt; python3 - /tmp/$1.raw <<'PY'
import sys,collections,re
c=collections.Counter(); inc=collections.Counter(); n=0
for l in open(sys.argv[1]):
    st,k=l.rsplit(' ',1); k=int(k); fr=st.split(';')
    if 'MainThread' not in st and 'phlo_ducklake' not in st: continue
    n+=k; ph=[f for f in fr if 'phlo' in f and 'site-packages' in f or 'phlo_' in f]
    for f in set(ph): inc[re.sub(r'.*site-packages/','',f)]+=k
for f,k in inc.most_common(75): print(round(k/25,1),f)
PY
}
shop() { new $N --template online-shop; cd $N
 rm -rf /tmp/ex; git -C "$CHECKOUT" ls-files examples/online-shop | while read f; do g=${f#examples/online-shop/}; mkdir -p $(dirname $g); cp "$CHECKOUT/$f" $g; done
 uv run -q python shop.py trade 2025-03-10 2025-03-12 | tail -1; uv run -q python shop.py trouble new-column 2025-03-09 | tail -1
 t $P materialize --select '*' --partition 2025-03-05 2>&1 | tail -3
 t $P materialize --select '*' --partition 2025-03-09 >/tmp/m1.txt 2>&1; tail -3 /tmp/m1.txt
 bucket $N | tail -1; q; t $P materialize --select '*' --partition 2025-03-10 2>&1 | tail -1
 duck $N | tail -2; $P storage show | head -4; q; t $P semantic query --metric revenue | tail -2
 t $P materialize --select '*' --partition 2025-03-11 2>&1 | tail -1
 prof mat materialize --select '*' --partition 2025-03-12
 t $P backup create 2>&1 | grep -i catalogue; duck $N --keep-keys | head -4
 t $P storage dropped | tail -5; t $P storage use motherduck --back --yes; $P storage show | head -4; q; cd ..; }
( shop ) > shop.txt 2>&1; cat shop.txt; echo $N > name
