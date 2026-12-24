"""Resolve environment files for shared and legacy project layouts."""

from pathlib import Path

SHARED_LAYOUT_MARKER = "# Phlo shared layout v1"

# Who has which role, and what each role may do. In git, as who may do what is reviewed.
ACCESS = "access"
ROLES_FILE = f"{ACCESS}/roles.yaml"
POLICIES_FILE = f"{ACCESS}/policies.yaml"
# Where both were before, which nothing reads any more.
OLD_ACCESS = ".phlo/authorization"


def access_files_to_move(root: Path) -> dict[Path, Path]:
    """Roles and rules that are still where Phlo no longer looks, and where each belongs."""
    places = {
        root / OLD_ACCESS / Path(name).name: root / name for name in (ROLES_FILE, POLICIES_FILE)
    }
    return {old: new for old, new in places.items() if old.is_file() and not new.exists()}


def project_env_paths(phlo_dir: Path) -> tuple[Path, ...]:
    """Return environment layers in precedence order, including absent files."""
    return (
        phlo_dir / ".env",
        phlo_dir / ".env.local",
        phlo_dir / "overrides" / ".env",
        phlo_dir / "secrets" / ".env",
    )


def _env_path(phlo_dir: Path, directory: str, legacy: str) -> Path:
    path = phlo_dir / directory / ".env"
    marker = phlo_dir / ".gitignore"
    if path.exists() or (marker.is_file() and SHARED_LAYOUT_MARKER in marker.read_text()):
        return path
    return phlo_dir / legacy


def env_defaults_path(phlo_dir: Path) -> Path:
    """Return the defaults destination for the project's current layout."""
    return _env_path(phlo_dir, "overrides", ".env")


def env_secrets_path(phlo_dir: Path) -> Path:
    """Return the secrets destination for the project's current layout."""
    return _env_path(phlo_dir, "secrets", ".env.local")
