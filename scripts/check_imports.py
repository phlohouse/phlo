"""Canonical enforcing entrypoint for import contracts and the complete AST graph."""

import os
import subprocess
import sys

from check_import_cycles import ROOT, main

if __name__ == "__main__":
    cmd = ["lint-imports"]
    if os.environ.get("CI"):
        cmd.append("--no-cache")
    result = subprocess.run(cmd, cwd=ROOT, check=False)
    graph_result = main()
    sys.exit(result.returncode or graph_result)
