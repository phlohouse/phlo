"""A Ctrl-C that lands where Python cannot raise it still stops the command."""

from __future__ import annotations

import subprocess
import sys
import textwrap


def test_a_discarded_interrupt_is_delivered_again() -> None:
    script = textwrap.dedent(
        """
        import signal, time
        import phlo.cli._interrupts

        class Finalised:
            def __del__(self):
                signal.raise_signal(signal.SIGINT)

        Finalised()
        print("carried on", flush=True)
        time.sleep(30)
        print("never stopped")
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=25, check=False
    )
    assert result.stdout == "carried on\n"
    assert result.returncode != 0 and "Exception ignored" not in result.stderr


def test_other_discarded_errors_are_still_reported() -> None:
    script = (
        "import phlo.cli._interrupts\n"
        "class Finalised:\n"
        "    def __del__(self): raise ValueError('kept')\n"
        "Finalised()\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0 and "ValueError: kept" in result.stderr
