"""Project template for the course on phlohouse.com: an empty project next to a small shop.

``shop.py`` stands in for the systems a data team loads from. The project gets a
copy of it, and the first week of what it produces in ``source/``.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from phlo.cli.templates.builtin import MinimalTemplate
from phlo.cli.templates.models import TemplateMetadata, TemplateRenderContext

_FIRST_WEEK = ("2025-03-03", "2025-03-09")


class OnlineShopTemplate:
    """Generate the project that the course on phlohouse.com starts from."""

    metadata = TemplateMetadata(
        name="online-shop",
        description="A shop's data to learn with",
        required_packages=("phlo",),
        generated_paths=(*MinimalTemplate.metadata.generated_paths, "shop.py", "source/"),
    )

    def render(self, context: TemplateRenderContext) -> None:
        """Write a minimal project, then let the shop trade for a week."""
        MinimalTemplate().render(context)
        ignored = context.project_dir / ".gitignore"
        ignored.write_text(ignored.read_text(encoding="utf-8") + "source/\n", encoding="utf-8")
        program = shutil.copy(Path(__file__).with_name("shop.py"), context.project_dir)
        for command in (["open"], ["trade", *_FIRST_WEEK]):
            subprocess.run([sys.executable, program, *command], check=True, capture_output=True)
