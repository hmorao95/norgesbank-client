"""
This module is the module entry point, so that ``python -m norgesbank`` works.

Delegates to :func:`norgesbank.cli.cli`, the Fire command line, as the
``norgesbank`` command installed by the package does.
"""

from __future__ import annotations  # For postponed evaluation of annotations

from norgesbank.cli import cli  # For the console-script entry point it runs

if __name__ == "__main__":
    cli()
