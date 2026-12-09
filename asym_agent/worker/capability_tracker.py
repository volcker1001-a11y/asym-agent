"""
Tarjeta de capacidades del obrero (plan v0.2, punto 3).

Diseño original: Qwen 4 Ultra (mesa redonda, 8 dic 2026).
Integración y ajustes: Poly —
  - las rutas viven en el workspace (como .asym_session.json), no en el CWD;
  - datetime con zona horaria (utcnow() está deprecado);
  - el "límite seguro" se calcula SOLO con delegaciones exitosas: el mayor
    tamaño que el obrero ya entregó bien una vez, no el mayor intentado.

El registro se alimenta de las delegaciones reales (delegate_task) y la
tarjeta se inyecta en el prompt del Orquestador para que delegue sabiendo
qué puede hacer su obrero y con qué tamaños.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict

LOG_NAME = ".asym_delegation_log.jsonl"


def _log_path(workspace: Path) -> Path:
    return Path(workspace) / LOG_NAME


def log_delegation(
    workspace: Path,
    task_type: str,
    input_size: int,
    output_size: int,
    success: bool,
    retries: int,
) -> None:
    """Registra una delegación para ajustar el perfil del obrero."""
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "task_type": task_type,
        "input_size": input_size,
        "output_size": output_size,
        "success": success,
        "retries": retries,
    }
    with open(_log_path(workspace), "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def generate_capability_card(workspace: Path, last_n: int = 50) -> str:
    """
    Genera la tarjeta de capacidades actualizada para el prompt del
    orquestador. Devuelve "" si aún no hay delegaciones registradas
    (el motor omite la tarjeta en ese caso).
    """
    log_file = _log_path(workspace)
    if not log_file.exists():
        return ""

    stats: Dict[str, Dict[str, float]] = {}
    with open(log_file, "r", encoding="utf-8") as f:
        lines = f.readlines()[-last_n:]

    for line in lines:
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        t_type = data.get("task_type", "otro")
        if t_type not in stats:
            stats[t_type] = {"successes": 0, "total": 0, "max_ok_output": 0, "retries_sum": 0}
        stats[t_type]["total"] += 1
        if data.get("success"):
            stats[t_type]["successes"] += 1
            if data.get("output_size", 0) > stats[t_type]["max_ok_output"]:
                stats[t_type]["max_ok_output"] = data["output_size"]
        stats[t_type]["retries_sum"] += data.get("retries", 0)

    if not stats:
        return ""

    card_lines = ["--- TARJETA DE CAPACIDADES DEL OBRERO (datos reales de delegaciones) ---"]
    for t_type, data in stats.items():
        success_rate = (data["successes"] / data["total"]) * 100
        avg_retries = data["retries_sum"] / data["total"]
        card_lines.append(
            f"- {t_type}: éxito {success_rate:.1f}% en {int(data['total'])} delegaciones, "
            f"mayor salida exitosa: {int(data['max_ok_output'])} caracteres, "
            f"reintentos promedio: {avg_retries:.1f}."
        )
    card_lines.append("Delega dentro de los tamaños con éxito comprobado; divide lo que los supere.")
    card_lines.append("----------------------------------------------------")
    return "\n".join(card_lines)
