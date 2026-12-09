from __future__ import annotations

import tempfile
from pathlib import Path

from asym_agent.worker.capability_tracker import generate_capability_card, log_delegation


def test_card_empty_without_log():
    with tempfile.TemporaryDirectory() as td:
        assert generate_capability_card(Path(td)) == ""


def test_card_reflects_real_delegations():
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td)
        log_delegation(ws, "python", input_size=500, output_size=1000, success=True, retries=0)
        log_delegation(ws, "python", input_size=800, output_size=3000, success=True, retries=1)
        # Un fracaso con salida ENORME no debe inflar el "límite seguro"
        log_delegation(ws, "python", input_size=900, output_size=9000, success=False, retries=2)

        assert (ws / ".asym_delegation_log.jsonl").exists()
        card = generate_capability_card(ws)
        assert "python" in card
        assert "66.7%" in card
        assert "mayor salida exitosa: 3000" in card
        assert "9000" not in card
