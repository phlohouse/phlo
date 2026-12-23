"""A cached package that is no longer installed must not become importable again."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_only_bytecode_without_its_source_goes(tmp_path) -> None:
    spec = importlib.util.spec_from_file_location("prune", ROOT / "scripts/prune_bytecode.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("kept/__init__", "kept/sub/a", "gone/__init__", "gone/sub/b", "kept/removed"):
        cached = Path(importlib.util.cache_from_source(str(tmp_path / f"{name}.py")))
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(b"")
        if name.startswith("kept") and name != "kept/removed":
            (tmp_path / f"{name}.py").write_text("")
    # pytest writes the plugins it rewrites under a name of its own.
    rewritten = next((tmp_path / "kept/__pycache__").glob("__init__*"))
    rewritten.with_name(rewritten.stem + "-pytest-9.2.0.pyc").write_bytes(b"")
    assert module.prune(tmp_path) == 3
    assert not (tmp_path / "gone").exists()
    assert sorted(path.name.split(".")[0] for path in tmp_path.rglob("*.pyc")) == [
        "__init__",
        "__init__",
        "a",
    ]
