# Contributing to Asym-Agent

Thanks for your interest in contributing to **Asym-Agent**!

## Development Setup

```bash
git clone https://github.com/volcker1001-a11y/asym-agent.git
cd asym-agent
pip install -e ".[dev]"
```

Optional pre-commit hooks:

```bash
pip install pre-commit
pre-commit install
```

## Before Opening a Pull Request

1. Keep changes focused and atomic.
2. If you add or reference a new environment variable in `asym_agent/`, declare it in `.env.example`.
3. Run the verification suite locally:

```bash
pytest tests/test_asym_agent/ -v
ruff check --select E9,F63,F7,F82 .
python scripts/check_env_consistency.py
```

4. Add or update unit tests in `tests/test_asym_agent/` for any new behavior or bug fix.
