"""Contracts for opening a backup beside the running project to read one table."""

from __future__ import annotations

import copy
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from phlo.backup import postgres, project_files, table_copy, volumes
from phlo.backup.errors import BackupError
from phlo.backup.stack import StackError, StackModel, parse_model
from phlo.backup.table_copy import (
    FOLDER,
    ProjectCopy,
    Shown,
    StackCopy,
    refuse_shared_volumes,
    remove_from_engine,
    require_engine_space,
    take_down,
    with_needs,
)
from phlo.cache_folders import mark_cache
from phlo.config.layout import env_defaults_path
from phlo.config.project_secrets import project_env_values
from phlo.logging import LogRouterHandler

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

GIB = 1024**3
DOCKER = "com.docker.compose.project"
PODMAN = "io.podman.compose.project"
COPY = "shop-table-restore"


@pytest.fixture(autouse=True)
def _silence_log_router(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(LogRouterHandler, "emit", lambda _self, _record: None)


def _write(path: Path, data: str | bytes = "v") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data) if isinstance(data, bytes) else path.write_text(data, encoding="utf-8")
    return path


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and not p.is_symlink() and FOLDER not in p.relative_to(root).parents
    }


def _pack(
    dest: Path, files: Mapping[str, str | bytes], paths: Sequence[str], provider: Any = None
) -> dict[str, Any]:
    stage = dest / ".stage"
    stage.mkdir(parents=True)
    for rel, content in files.items():
        _write(stage / rel, content)
    ev = project_files.backup(stage, [Path(p) for p in paths], dest)
    shutil.rmtree(stage)
    if provider is not None:
        ev["secrets_provider"] = dict(provider)
    return ev


def _bind(source: Path | str, target: str, *, ro: bool = False) -> dict[str, Any]:
    m: dict[str, Any] = {"type": "bind", "source": str(source), "target": target}
    return {**m, "read_only": True} if ro else m


def _vol(source: str, target: str = "/data") -> dict[str, Any]:
    return {"type": "volume", "source": source, "target": target}


def _vrec(name: str, *, present: bool = True, digest: str = "abc") -> dict[str, Any]:
    rec: dict[str, Any] = {"name": f"shop_{name}", "present": present}
    return {**rec, "file": f"{name}.tar.gz", "tree_sha256": digest} if present else rec


class FakeEngine:
    """In-memory container engine tracking containers, volumes, networks, disk, and events."""

    def __init__(self, *, free_bytes: int = 20 * GIB) -> None:
        self.free_bytes = free_bytes
        self.containers: dict[str, dict[str, str]] = {}
        self.volumes: dict[str, dict[str, str]] = {}
        self.networks: dict[str, dict[str, str]] = {}
        self._stores = {"ps": self.containers, "volume": self.volumes, "network": self.networks}
        self.events: list[tuple[Any, ...]] = []
        self.commands: list[list[str]] = []
        self.down_error: Exception | None = None

    def seed(self, proj: str, label: str | None = DOCKER, svc: str = "pg", vol: str = "v") -> None:
        lbl, tag = ({label: proj}, f"{proj}-") if label else ({}, f"{proj}-u-")
        self.containers[f"{tag}{svc}"] = dict(lbl)
        self.volumes[f"{tag}{vol}"] = dict(lbl)
        self.networks[f"{tag}{svc}-net"] = dict(lbl)

    def has(self, project: str) -> bool:
        return any(project in lbl.values() for s in self._stores.values() for lbl in s.values())

    def run(self, cmd: Sequence[str]) -> bytes:
        argv = list(cmd)
        self.commands.append(argv)
        if "--entrypoint" in argv and "df" in argv:
            k = self.free_bytes // 1024
            return f"FS 1K Used Avail Cap Mnt\n/dev/vda {k * 2} {k} {k} 50% /\n".encode()
        if argv[1:3] in (["ps", "-aq"], ["volume", "ls"], ["network", "ls"]):
            key, val = argv[argv.index("--filter") + 1].removeprefix("label=").split("=", 1)
            ids = [n for n, lbl in self._stores[argv[1]].items() if lbl.get(key) == val]
            return ("\n".join(ids) + ("\n" if ids else "")).encode()
        if argv[1] == "rm" or argv[1:3] in (["volume", "rm"], ["network", "rm"]):
            store = self.containers if argv[1] == "rm" else self._stores[argv[1]]
            cut = "--volumes" if argv[1] == "rm" else "--force"
            for item in argv[argv.index(cut) + 1 if cut in argv else 3 :]:
                store.pop(item, None)
            return b""
        if "down" in argv:
            if self.down_error is not None:
                raise self.down_error
            proj = argv[argv.index("-p") + 1]
            self.events.append(("down", proj))
            for store in self._stores.values():
                for k in [name for name, lbl in store.items() if proj in lbl.values()]:
                    del store[k]
            return b""
        raise AssertionError(f"unexpected engine command: {argv}")


class FakeComposeStack:
    """ComposeStack fake backed by FakeEngine and written Compose JSON files."""

    def __init__(
        self,
        project_dir: Path,
        *,
        engine: FakeEngine,
        name: str = "shop",
        raw: Mapping[str, Any] | None = None,
        resolved: Mapping[str, Any] | None = None,
        backend: Any = None,
    ) -> None:
        self.project_dir, self.phlo_dir = project_dir, project_dir / ".phlo"
        self.project_name = name
        self.backend = backend or SimpleNamespace(name="docker")
        self.engine = self.backend.name
        self._engine, self._raw, self._resolved = engine, raw, resolved

    def config(self, *, interpolate: bool = True) -> dict[str, Any]:
        src = self._resolved if interpolate else self._raw
        if src is not None:
            return copy.deepcopy(dict(src))
        return json.loads((self.phlo_dir / "docker-compose.yml").read_text(encoding="utf-8"))

    def model(self) -> StackModel:
        data = self.config(interpolate=True)
        vols = {
            k: v if (v or {}).get("name") else {**(v or {}), "name": f"{self.project_name}_{k}"}
            for k, v in (data.get("volumes") or {}).items()
        }
        return parse_model({**data, "volumes": vols})

    def running_services(self) -> list[str]:
        return []

    def compose_cmd(self, *args: str, all_profiles: bool = False) -> list[str]:
        base = [self.engine, "compose", "-p", self.project_name]
        return [*base, "--profile", "*", *args] if all_profiles else [*base, *args]

    def helper_run_args(self) -> list[str]:
        return [self.engine, "run", "--rm", "--network", "none", "--user", "0:0"]

    def run(self, cmd: Sequence[str], **_kw: Any) -> bytes:
        return self._engine.run(cmd)

    def up(self, services: Sequence[str], *, wait: bool = True) -> None:
        names = list(services)
        self._engine.events.append(("up", self.project_name, names))
        lbl = {DOCKER: self.project_name}
        for svc in names:
            self._engine.containers[f"{self.project_name}-{svc}"] = dict(lbl)
        for vol in self.model().volumes.values():
            self._engine.volumes.setdefault(vol, dict(lbl))
        self._engine.networks.setdefault(f"{self.project_name}_default", dict(lbl))

    def helper(self, volume: str, script: str, *, image: str, read_only: bool, **_kw: Any) -> bytes:
        self._engine.events.append(("helper", volume, read_only))
        if not read_only and "find /volume -mindepth 1 -delete" in script:
            target = Path(volume)
            for root, dirs, files in os.walk(target, topdown=True):
                rp = Path(root)
                rp.chmod(0o700)
                for n in (*dirs, *files):
                    (rp / n).chmod(0o700 if n in dirs else 0o600)
            for child in list(target.iterdir()):
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child)
                else:
                    child.unlink()
        return b""


def _setup_stack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **opts: Any
) -> tuple[FakeEngine, FakeComposeStack, Path, dict[str, Any]]:
    eng: FakeEngine = opts.get("engine") or FakeEngine()
    proj = tmp_path / "shop"
    _write(proj / "phlo.yaml", "name: shop\n")
    _write(proj / ".phlo/.env", "POSTGRES_PASSWORD=live-pg\n")
    _write(proj / ".phlo/.gitignore", ".env\n")
    _write(proj / "domains/orders.py", "rows = 1\n")

    deps = {
        "tls-setup": {"condition": "service_completed_successfully"},
        "catalog": {"condition": "service_started"},
    }
    base_svc: dict[str, Any] = {
        "postgres": {"image": "postgres:18", "environment": {"PG": "${POSTGRES_PASSWORD}"}},
        "tls-setup": {"image": "alpine:3"},
        "catalog": {"build": "."},
        "store": {"image": "store:1", "labels": {"phlo.backup.tables": "true"}, "depends_on": deps},
        "worker": {"image": "worker:1"},
    }
    svc = {**opts.get("services", base_svc), **(opts.get("extra_services") or {})}
    base_mnt = {
        "postgres": [_vol("pgdata", "/pg")],
        "store": [_vol("store-data")],
        "worker": [_bind(proj, "/app")],
    }
    mnt = {**opts.get("mounts", base_mnt), **(opts.get("extra_mounts") or {})}
    vkeys, renv = opts.get("vol_keys", ("pgdata", "store-data")), opts.get("resolved_env") or {}
    raw = {"services": svc, "volumes": {k: {} for k in vkeys}, **(opts.get("extras") or {})}
    rsvc = {
        n: {"image": s.get("image", ""), "environment": renv.get(n, {}), "volumes": mnt.get(n, [])}
        for n, s in svc.items()
    }
    res = {"services": rsvc, "volumes": {k: {"name": f"shop_{k}"} for k in vkeys}}
    live = FakeComposeStack(proj, engine=eng, name="shop", raw=raw, resolved=res)

    set_dir = tmp_path / "set"
    bfiles = opts.get("backup_files") or {
        "phlo.yaml": "name: shop\n",
        ".phlo/.env": "POSTGRES_PASSWORD=old\n",
    }
    proj_ev = _pack(set_dir / "project", bfiles, list(bfiles), opts.get("secrets_provider"))
    _write(set_dir / "postgres/app.dump", b"x" * opts.get("dump_size", 1024))
    vols = opts.get("vol_evidence", {"store-data": _vrec("store-data")})
    for rec in vols.values():
        if rec.get("present") and rec.get("file"):
            _write(set_dir / "volumes" / str(rec["file"]), b"v" * opts.get("archive_size", 2048))
    parts: dict[str, Any] = {
        "project": proj_ev,
        "postgres": {"databases": {"app": {"file": "app.dump", "rows": {"orders": 2}}}},
        "volumes": {"volumes": vols},
    }

    def fake_pg(s: Any, _src: Path, ev: dict[str, Any], prog: Any) -> dict[str, Any]:
        prog("pg detail")
        eng.events.append(("postgres.restore", s.project_name))
        default_rows = {d: dict(r["rows"]) for d, r in ev["databases"].items()}
        return {"databases": opts.get("pg_rows", default_rows)}

    def fake_vol(s: Any, _src: Path, ev: dict[str, Any], prog: Any) -> dict[str, Any]:
        prog("vol detail")
        vev = ev.get("volumes") or {}
        eng.events.append(("volumes.restore", s.project_name, sorted(vev)))
        if "fail_volumes" in opts:
            raise opts["fail_volumes"]
        digs = opts.get("vol_digests") or {}
        out = {
            k: {"tree_sha256": digs.get(k, r["tree_sha256"]), "files": 1, "present": True}
            for k, r in vev.items()
            if r.get("present")
        }
        return {"volumes": out}

    def open_stack(p: Path, **kw: Any) -> FakeComposeStack:
        return FakeComposeStack(p, engine=eng, name=kw["name"], backend=kw.get("backend"))

    monkeypatch.setattr(table_copy, "ComposeStack", open_stack)
    monkeypatch.setattr(postgres, "restore", fake_pg)
    monkeypatch.setattr(
        postgres,
        "use_configured_password",
        lambda s: eng.events.append(("postgres.password", s.project_name)),
    )
    monkeypatch.setattr(volumes, "restore", fake_vol)
    return eng, live, set_dir, parts


@pytest.fixture
def sample_project(tmp_path: Path) -> Path:
    proj = tmp_path / "shop"
    rels = [
        "phlo.yaml",
        "README.md",
        "wf/a",
        ".cache/c",
        ".local/s",
        "x.egg-info/P",
        "src/app.py",
        "src/p.egg-info/P",
        "d/keep",
        "d/held",
        ".phlo/certs/ca",
        ".phlo/secrets/.env",
    ]
    for rel in rels:
        _write(proj / rel, f"live-{rel}")
    (proj / "broken").symlink_to(proj / "nope")
    for rel in ("dl_cache", ".phlo/dl", ".phlo/a/b/d3", ".phlo/a/b/c/d4", ".phlo/backups/x"):
        mark_cache(proj / rel)
    return proj


@pytest.mark.parametrize(("has_settings", "has_gi"), [(True, False), (False, True)])
def test_unpack_owner_only_and_lends_missing_files(
    tmp_path: Path, has_settings: bool, has_gi: bool
) -> None:
    proj = tmp_path / "shop"
    _write(proj / "phlo.yaml", "name: now\n")
    _write(proj / "access/roles.yaml", "roles: [admin]\n")
    _write(proj / ".phlo/.gitignore", "# Phlo shared layout v1\n")
    _write(proj / ".phlo/lake/orders.parquet", b"now")
    before = _snapshot(proj)

    files: dict[str, str | bytes] = {".phlo/lake/orders.parquet": b"then"}
    paths = [".phlo/lake"]
    if has_settings:
        files["phlo.yaml"], paths = "name: then\n", [*paths, "phlo.yaml"]
    if has_gi:
        files[".phlo/.gitignore"], paths = "then-gi\n", [*paths, ".phlo/.gitignore"]
    ev = _pack(tmp_path / "bk", files, paths)
    cp = ProjectCopy(proj, ev)
    cp.unpack(tmp_path / "bk", ev)

    assert stat.S_IMODE(cp.root.stat().st_mode) == 0o700
    assert (cp.root / ".phlo/lake/orders.parquet").read_bytes() == b"then"
    want_y = "name: then\n" if has_settings else "name: now\n"
    want_g = "then-gi\n" if has_gi else "# Phlo shared layout v1\n"
    assert (cp.root / "phlo.yaml").read_text() == want_y
    assert (cp.root / "access/roles.yaml").is_file() is (not has_settings)
    assert (cp.root / ".phlo/.gitignore").read_text() == want_g
    assert cp.holds(Path(".phlo/.gitignore")) and _snapshot(proj) == before


def test_shown_lends_ro_caches_writable_and_skips_tools(sample_project: Path) -> None:
    ev = {"paths": [{"path": "phlo.yaml"}, {"path": "d/held"}]}
    shown = list(ProjectCopy(sample_project, ev).shown())
    want = [
        Shown(Path(".cache"), writable=True),
        Shown(Path(".phlo/certs")),
        Shown(Path(".phlo/dl"), writable=True),
        Shown(Path(".phlo/a/b/d3"), writable=True),
        Shown(Path("README.md")),
        Shown(Path("d/keep")),
        Shown(Path("dl_cache"), writable=True),
        Shown(Path("src/app.py")),
        Shown(Path("wf")),
    ]
    assert shown == want
    certs_held = list(ProjectCopy(sample_project, {"paths": [{"path": ".phlo/certs"}]}).shown())
    assert Shown(Path(".phlo/certs")) not in certs_held


def test_mounts_isolates_project_and_omits_absent_files(sample_project: Path) -> None:
    proj = sample_project
    _write(proj / "absent.conf")
    _write(proj / "held/f")
    (proj / "absent_dir").mkdir()
    specs = (
        ("absent.conf", "absent"),
        ("absent_dir", "absent"),
        ("held", "dir"),
        ("d/held", "file"),
    )
    cp = ProjectCopy(proj, {"paths": [{"path": p, "kind": k} for p, k in specs]})
    _write(cp.root / "held/old")
    _write(cp.root / "d/held", "old")

    cases = (
        ("/var/run/docker.sock", "/sock", False, [_bind("/var/run/docker.sock", "/sock")]),
        (proj / "absent.conf", "/a", False, []),
        (proj / "absent_dir", "/ad", False, [_bind(cp.root / "absent_dir", "/ad")]),
        (proj / "held", "/h", False, [_bind(cp.root / "held", "/h")]),
        (proj / "README.md", "/R", False, [_bind(proj / "README.md", "/R", ro=True)]),
        (proj / "wf", "/wf", True, [_bind(proj / "wf", "/wf", ro=True)]),
    )
    for src, tgt, ro, exp in cases:
        assert cp.mounts(_bind(src, tgt, ro=ro)) == exp
    assert not (cp.root / "absent.conf").exists() and (cp.root / "absent_dir").is_dir()

    mix = {m["target"]: m for m in cp.mounts(_bind(proj / "d", "/d", ro=True))}
    assert mix["/d"]["source"] == str(cp.root / "d") and "/d/held" not in mix
    assert mix["/d/keep"] == _bind(proj / "d/keep", "/d/keep", ro=True)

    root_m = {m["target"]: m for m in cp.mounts(_bind(proj, "/app"))}
    assert root_m["/app"]["source"] == str(cp.root) and root_m["/app/.cache"]["read_only"] is False
    assert root_m["/app/README.md"]["read_only"] is True and (cp.root / "README.md").is_file()
    assert not {"/app/.local", "/app/x.egg-info", "/app/absent.conf", "/app/held"} & set(root_m)
    assert cp.file(str(proj / "d/held")) == str(cp.root / "d/held")
    assert cp.file(str(proj / "README.md")) == str(proj / "README.md")
    assert cp.file("/etc/hosts") == "/etc/hosts"


def test_link_shown_symlinks_lent_without_replacing_backup(sample_project: Path) -> None:
    proj = sample_project
    cp = ProjectCopy(proj, {"paths": [{"path": "phlo.yaml"}, {"path": "d/held"}]})
    kept = (("phlo.yaml", "then"), ("d/held", "backup-h"), ("README.md", "existing"))
    for rel, txt in kept:
        _write(cp.root / rel, txt)

    cp.link_shown()
    cp.link_shown()

    for rel in ("wf", "d/keep", ".phlo/certs"):
        assert (cp.root / rel).is_symlink() and (cp.root / rel).resolve() == (proj / rel).resolve()
    for rel, txt in kept:
        assert not (cp.root / rel).is_symlink() and (cp.root / rel).read_text() == txt
    assert not (cp.root / ".local").exists() and not (cp.root / "x.egg-info").exists()


_NODES = ("a", "b", "c", "d", "e")
_DEPS = st.frozensets(st.sampled_from((*_NODES, "missing")), max_size=3)
_SPEC = st.one_of(
    st.just({}),
    _DEPS.map(lambda d: {"depends_on": list(d)}),
    _DEPS.map(lambda d: {"depends_on": {k: {"condition": "service_started"} for k in d}}),
)
_GRAPH = st.tuples(
    st.dictionaries(st.sampled_from(_NODES), _SPEC, max_size=5),
    st.lists(st.sampled_from((*_NODES, "unknown")), max_size=4),
)


@given(graph=_GRAPH)
def test_with_needs_returns_exact_closure_for_any_graph(
    graph: tuple[dict[str, dict[str, Any]], list[str]],
) -> None:
    services, wanted = graph
    result = with_needs(services, wanted)
    assert result == sorted(set(result)) and set(result) <= set(services)
    expected = set(wanted) & set(services)
    while True:
        grown = expected | {
            d for n in expected for d in (services[n].get("depends_on") or ()) if d in services
        }
        if grown == expected:
            break
        expected = grown
    assert set(result) == expected


@pytest.mark.parametrize(
    ("needed", "free", "free_text"),
    [
        (0, GIB, None),
        (2 * GIB, 3 * GIB, None),
        (2 * GIB + 1, 3 * GIB, "3.0 GB free"),
        (5 * GIB, 2 * GIB, "2.0 GB free"),
    ],
)
def test_require_engine_space_boundary(
    tmp_path: Path, needed: int, free: int, free_text: str | None
) -> None:
    res = {"services": {"postgres": {"image": "postgres:18"}}, "volumes": {}}
    stack = FakeComposeStack(tmp_path, engine=FakeEngine(free_bytes=free), resolved=res)
    if free_text is None:
        require_engine_space(stack, needed)
    else:
        with pytest.raises(BackupError, match=free_text):
            require_engine_space(stack, needed)


@pytest.mark.parametrize(
    ("copy_vols", "live_vols", "rejected"),
    [
        ({"pg": "c_pg", "s": "c_s"}, {"pg": "live_pg"}, ()),
        ({"pg": "c_pg"}, None, ()),
        ({"s": "shared"}, {"s": "live_s"}, ("shared",)),
        ({"s": "c-extra_s", "p": "c"}, {"s": "live_s"}, ("c", "c-extra_s")),
        ({"s": "c_s"}, {"s": "c_s"}, ("c_s",)),
    ],
)
def test_refuse_shared_volumes_rejects_foreign_prefix_and_live(
    copy_vols: dict[str, str], live_vols: dict[str, str] | None, rejected: tuple[str, ...]
) -> None:
    model = StackModel(services={}, volumes=copy_vols)
    live = StackModel(services={}, volumes=live_vols) if live_vols is not None else None
    if not rejected:
        refuse_shared_volumes("c", model, live)
    else:
        with pytest.raises(BackupError) as exc:
            refuse_shared_volumes("c", model, live)
        assert all(name in str(exc.value) for name in rejected)


def test_remove_from_engine_handles_docker_podman_and_empty(tmp_path: Path) -> None:
    eng = FakeEngine()
    eng.seed("shop", DOCKER, "pg", "live")
    live = FakeComposeStack(tmp_path, engine=eng, name="shop")

    # Nothing matching copy: no remove command runs.
    remove_from_engine(live, COPY)
    assert not any("rm" in cmd for cmd in eng.commands) and eng.has("shop")

    eng.seed(COPY, DOCKER, "pg", "v1")
    eng.seed(COPY, PODMAN, "st", "v2")
    eng.seed(f"{COPY}-other", PODMAN, "pg", "other")
    eng.seed("stray", None, "x", "u")
    remove_from_engine(live, COPY)

    assert not eng.has(COPY)
    assert set(eng.containers) == {"shop-pg", f"{COPY}-other-pg", "stray-u-x"}
    assert set(eng.volumes) == {"shop-live", f"{COPY}-other-other", "stray-u-u"}
    assert set(eng.networks) == {"shop-pg-net", f"{COPY}-other-pg-net", "stray-u-x-net"}


@pytest.mark.parametrize("error", [None, StackError("down"), RuntimeError("boom"), OSError("io")])
def test_take_down_removes_copy_and_swallows_errors(
    tmp_path: Path, error: Exception | None
) -> None:
    eng = FakeEngine()
    eng.seed("shop")
    eng.seed(COPY)
    eng.down_error = error
    take_down(FakeComposeStack(tmp_path, engine=eng, name=COPY))
    assert eng.has("shop") and eng.has(COPY) is (error is not None)


@pytest.mark.parametrize("with_store", [True, False])
def test_open_orders_startup_and_skips_one_shot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_store: bool
) -> None:
    opts: dict[str, Any] = {}
    if not with_store:
        one = {"init": {"condition": "service_completed_successfully"}}
        svc = {
            "postgres": {"image": "postgres:18", "depends_on": one},
            "init": {"image": "a:1"},
            "worker": {"image": "w:1"},
        }
        opts = {"services": svc, "mounts": {}, "vol_keys": (), "vol_evidence": {}}
    eng, live, set_dir, parts = _setup_stack(tmp_path, monkeypatch, **opts)
    msgs: list[str] = []
    cp = StackCopy(live, "worker")
    cp.open(set_dir, parts, msgs.append)

    want: list[tuple[Any, ...]] = [
        ("up", COPY, ["postgres"]),
        ("postgres.restore", COPY),
        ("volumes.restore", COPY, ["store-data"] if with_store else []),
    ]
    if with_store:
        want.append(("up", COPY, ["catalog", "store"]))
    assert eng.events == want and not any("detail" in m for m in msgs)
    written = json.loads((cp.root / ".phlo/docker-compose.yml").read_text())
    if with_store:
        assert "tls-setup" in written["services"]
        assert written["services"]["catalog"]["image"] == "shop-catalog"


def test_open_lists_all_restore_mismatches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    eng, live, set_dir, parts = _setup_stack(
        tmp_path, monkeypatch, pg_rows={"app": {"orders": 9}}, vol_digests={"store-data": "bad"}
    )
    with pytest.raises(BackupError) as exc:
        StackCopy(live, "worker").open(set_dir, parts, lambda _m: None)
    msg = str(exc.value)
    assert "database app row counts differ" in msg and "volume store-data content differs" in msg
    assert [ev for ev in eng.events if ev[0] == "up"] == [("up", COPY, ["postgres"])]


@pytest.mark.parametrize(
    ("reader", "free", "match"),
    [
        ("missing", 20 * GIB, "no missing service"),
        ("worker", 2048 + 5 * 4096 + GIB - 1024, "GB free"),
    ],
)
def test_open_refuses_bad_reader_and_low_disk_before_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reader: str, free: int, match: str
) -> None:
    vol_ev = {"store-data": _vrec("store-data"), "empty": _vrec("empty", present=False)}
    eng, live, set_dir, parts = _setup_stack(
        tmp_path,
        monkeypatch,
        engine=FakeEngine(free_bytes=free),
        dump_size=4096,
        archive_size=2048,
        vol_evidence=vol_ev,
    )
    cp = StackCopy(live, reader)
    with pytest.raises(BackupError, match=match):
        cp.open(set_dir, parts, lambda _m: None)
    assert not cp.root.exists() and not eng.events


def test_open_keeps_env_refs_mode_0600_and_drops_personal_compose(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = tmp_path / "shop"
    env_p, orders = str(proj / ".phlo/.env"), str(proj / "domains/orders.py")
    pg_env = {"PG": "${POSTGRES_PASSWORD}", "EX": "${STORE_SECRET:?x}"}
    svc = {
        "postgres": {
            "image": "postgres:18",
            "environment": pg_env,
            "env_file": env_p,
            "configs": ["held", {"source": "ext", "target": "/ext"}],
            "secrets": ["unheld", "env_s"],
        },
        "worker": {"image": "w:1", "env_file": [{"path": env_p, "required": True}]},
    }
    cfgs = {
        "held": {"name": "o", "file": str(proj / "phlo.yaml")},
        "ext": {"external": True, "name": "corp"},
        "unused": {"file": str(proj / "u")},
    }
    secs = {"unheld": {"file": orders}, "env_s": {"environment": "TOK"}, "unused": {"file": "n"}}
    bfiles = {
        "phlo.yaml": "name: shop\n",
        ".phlo/.env": "POSTGRES_PASSWORD=old\nSTORE_SECRET=old\n",
        **{p.as_posix(): "services: {}\n" for p in project_files.PERSONAL_COMPOSE},
    }
    pg_mnts = [_vol("pgdata", "/pg"), {"type": "tmpfs", "target": "/tmp"}]
    _eng, live, set_dir, parts = _setup_stack(
        tmp_path,
        monkeypatch,
        services=svc,
        mounts={"postgres": pg_mnts},
        vol_keys=("pgdata",),
        resolved_env={"postgres": {"PG": "secret-pg", "EX": "secret-store"}},
        extras={"configs": cfgs, "secrets": secs},
        backup_files=bfiles,
        vol_evidence={},
    )
    for rel in project_files.PERSONAL_COMPOSE:
        _write(live.project_dir / rel, "services: {}\n")

    cp = StackCopy(live, "worker")
    cp.open(set_dir, parts, lambda _m: None)

    compose = cp.root / ".phlo/docker-compose.yml"
    text = compose.read_text()
    assert stat.S_IMODE(compose.stat().st_mode) == 0o600
    assert "secret-pg" not in text and "secret-store" not in text
    parsed = json.loads(text)
    pg_out = parsed["services"]["postgres"]
    assert pg_out["environment"] == pg_env
    assert pg_out["env_file"] == [{"path": str(cp.root / ".phlo/.env"), "required": False}]
    assert parsed["configs"] == {
        "held": {"file": str(cp.root / "phlo.yaml")},
        "ext": {"external": True, "name": "corp"},
    }
    assert parsed["secrets"] == {"unheld": {"file": orders}, "env_s": {"environment": "TOK"}}
    for rel in project_files.PERSONAL_COMPOSE:
        assert not (cp.root / rel).exists() and (live.project_dir / rel).is_file()


def test_open_lends_missing_required_env_without_replacing_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    refs = {"K": "${KEPT:?x}", "A": "${ADDED:?x}", "M": "${MISS:?x}", "O": "${OPT:-d}"}
    svc = {"postgres": {"image": "postgres:18", "environment": refs}, "worker": {"image": "w:1"}}
    bfiles = {"phlo.yaml": "name: shop\n", ".phlo/.env": "KEPT=from-backup"}
    _eng, live, set_dir, parts = _setup_stack(
        tmp_path,
        monkeypatch,
        services=svc,
        mounts={},
        vol_keys=(),
        backup_files=bfiles,
        vol_evidence={},
    )
    _write(live.phlo_dir / ".env", "KEPT=from-now\nADDED=from-now\nOPT=extra-now\n")

    cp = StackCopy(live, "worker")
    cp.open(set_dir, parts, lambda _m: None)

    env = project_env_values(cp.root / ".phlo")
    assert env["KEPT"] == "from-backup" and env["ADDED"] == "from-now"
    assert "OPT" not in env and "MISS" not in env
    assert stat.S_IMODE(env_defaults_path(cp.root / ".phlo").stat().st_mode) == 0o600


@pytest.mark.parametrize("provider", [{"provider": "aws", "version": "v2"}, None])
def test_open_uses_configured_password_only_with_secret_manager(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: dict[str, str] | None
) -> None:
    eng, live, set_dir, parts = _setup_stack(tmp_path, monkeypatch, secrets_provider=provider)
    StackCopy(live, "worker").open(set_dir, parts, lambda _m: None)
    pw = ("postgres.password", COPY)
    if provider is not None:
        assert eng.events.index(pw) > eng.events.index(("postgres.restore", COPY))
    else:
        assert pw not in eng.events


def test_open_omits_service_missing_volumes_and_reports_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    eng, live, set_dir, parts = _setup_stack(
        tmp_path,
        monkeypatch,
        extra_services={"newer": {"image": "n:1", "labels": {"phlo.backup.tables": "true"}}},
        extra_mounts={"newer": [_vol("store-data"), _vol("newer-data", "/new")]},
        vol_keys=("pgdata", "store-data", "newer-data"),
        vol_evidence={"store-data": _vrec("store-data"), "unused": _vrec("unused", present=False)},
    )
    msgs: list[str] = []
    cp = StackCopy(live, "worker")
    cp.open(set_dir, parts, msgs.append)

    written = json.loads((cp.root / ".phlo/docker-compose.yml").read_text())
    assert "store" in written["services"] and "newer" not in written["services"]
    assert ("volumes.restore", COPY, ["store-data"]) in eng.events
    assert ("up", COPY, ["catalog", "store"]) in eng.events
    assert any("newer" in m and "Leaving out" in m for m in msgs)


def test_run_uses_new_reader_container_without_starting_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    eng, live, set_dir, parts = _setup_stack(tmp_path, monkeypatch)
    cp = StackCopy(live, "worker")
    cp.open(set_dir, parts, lambda _m: None)
    before, seen = dict(eng.containers), {}

    def fake_run(argv: Sequence[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        seen["argv"], seen["cwd"] = list(argv), kw["cwd"]
        return subprocess.CompletedProcess(list(argv), 0, '{"tables": ["raw.orders"]}\n', "")

    monkeypatch.setattr(table_copy.subprocess, "run", fake_run)
    result = cp.run(["phlo", "backup", "table-export"])

    want = f"docker compose -p {COPY} --profile * run --rm --no-deps -T worker phlo backup table-export"
    assert result.returncode == 0 and json.loads(result.stdout) == {"tables": ["raw.orders"]}
    assert seen == {"argv": want.split(), "cwd": cp.root} and eng.containers == before


def test_close_removes_all_resources_after_open_and_halfway_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    eng, live, set_dir, parts = _setup_stack(tmp_path / "ok", monkeypatch)
    eng.seed("shop")
    cp = StackCopy(live, "worker")
    cp.open(set_dir, parts, lambda _m: None)
    eng.seed(COPY, PODMAN, "st", "extra")
    cp.close()
    assert not cp.root.exists() and not eng.has(COPY) and eng.has("shop")

    eng2, live2, set_dir2, parts2 = _setup_stack(
        tmp_path / "fail", monkeypatch, fail_volumes=StackError("died")
    )
    eng2.seed("shop")
    with pytest.raises(StackError, match="died"):
        StackCopy(live2, "worker").open(set_dir2, parts2, lambda _m: None)
    StackCopy(live2, "worker").close()
    assert not (live2.project_dir / FOLDER).exists() and not eng2.has(COPY) and eng2.has("shop")

    _write(live2.project_dir / FOLDER / "partial.txt")
    eng2.seed(COPY, DOCKER, "st", "stray")
    ev_n = len(eng2.events)
    StackCopy(live2, "worker").close()
    assert not (live2.project_dir / FOLDER).exists() and not eng2.has(COPY)
    assert not any(ev[0] == "down" for ev in eng2.events[ev_n:])
    StackCopy(live2, "worker").close()


def test_close_removes_foreign_owned_files_via_engine_helper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    eng, live, set_dir, parts = _setup_stack(tmp_path, monkeypatch)
    cp = StackCopy(live, "worker")
    cp.open(set_dir, parts, lambda _m: None)
    locked = cp.root / "foreign"
    _write(locked / "data.bin", b"other-user")
    locked.chmod(0o500)
    try:
        cp.close()
    finally:
        if locked.exists():
            locked.chmod(0o700)
    assert not cp.root.exists() and ("helper", str(cp.root), False) in eng.events
