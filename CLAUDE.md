# CLAUDE.md

This project's agent instructions live in [AGENTS.md](AGENTS.md). Read and follow
them.

@AGENTS.md

Key reminders for this repo:

- Run the full quality gate before committing (see AGENTS.md): ruff,
  ruff-format, codespell, deptry, interrogate, mypy, ty, pytest (pytest also
  checks the version agrees across pyproject, CITATION and the README), the
  docs build and `uv lock --check`.
- Branch, open a PR, squash-merge when CI is green.
- Commit as the repository owner.
- Tests never hit the API: stub HTTP with `responses` through
  `tests/conftest.py`'s `add_route`; the fixtures are synthetic.
- `data.norges-bank.no/robots.txt` disallows AI agents (`Claude-User`,
  `ClaudeBot`, ...). Do not fetch from it as an agent; the owner runs the
  live checks (`uv run pytest -m live`).
- Never try to get past a bot challenge; the client raises
  `BotChallengeError`.
- No response cache. Keep it that way.
- Releases bump the version in `pyproject.toml`, `CITATION.cff`,
  `src/norgesbank/__init__.py`, the README citation and `uv.lock` together.
- Citation and data terms: keep `CITATION.cff`, the README citation and the
  README "Data and terms" section up to date; credit Norges Bank as the
  source and commit no real API answers.
