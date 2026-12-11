"""Module entry point, so that ``python -m norgesbank`` works.

Delegates to :func:`norgesbank.cli.cli`, the Fire command line, as the
``norgesbank`` command installed by the package does.
"""

from __future__ import annotations

from norgesbank.cli import cli

if __name__ == "__main__":
    cli()
