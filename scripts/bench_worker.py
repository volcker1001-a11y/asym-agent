"""
Benchmark de autorreparación del obrero crudo (sin Asym Agent).

Artefacto de Qwen 4 Ultra (mesa redonda, 8 dic 2026). Se ejecuta en la
estación del operador contra su llama-server (ver scripts/start_worker.sh).
Dependencia extra: requests (no es dependencia del paquete asym_agent).

Mide: dada una tarea, ¿el obrero corrige su propio código cuando la
validación determinista le devuelve el error? Reporta intentos, tokens
y tokens por segundo.
"""
import ast
import json
import time

import requests

WORKER_URL = "http://localhost:8081/v1/completions"
MODEL_NAME = "qwen-worker"


def benchmark_self_repair(task_prompt: str, max_retries: int = 2):
    """Mide la capacidad del obrero de corregir su propio código tras un error simulado."""
    metrics = {"attempts": 0, "success": False, "total_tokens": 0, "time_elapsed": 0}

    current_prompt = task_prompt
    start_time = time.time()

    for attempt in range(max_retries + 1):
        metrics["attempts"] += 1
        payload = {
            "model": MODEL_NAME,
            "prompt": current_prompt,
            "temperature": 0.0,
            "max_tokens": 1024,
        }

        response = requests.post(WORKER_URL, json=payload)
        response.raise_for_status()
        result = response.json()

        generated_text = result["choices"][0]["text"]
        metrics["total_tokens"] += result["usage"]["completion_tokens"]

        # Validación determinista (ej. ast.parse)
        is_valid, error_msg = mock_deterministic_validation(generated_text)

        if is_valid:
            metrics["success"] = True
            break
        else:
            # Prompt de reintento con el error (sin deriva: parte de la tarea original)
            current_prompt = (
                f"{task_prompt}\n\n[ERROR DE VALIDACIÓN DETECTADO]\n{error_msg}\n\n"
                "[INSTRUCCIÓN]\nCorrige únicamente el fragmento fallido manteniendo "
                "el contrato de salida original."
            )

    metrics["time_elapsed"] = time.time() - start_time
    metrics["tokens_per_second"] = (
        metrics["total_tokens"] / metrics["time_elapsed"] if metrics["time_elapsed"] else 0
    )
    return metrics


def mock_deterministic_validation(code: str):
    try:
        ast.parse(code)
        return True, ""
    except SyntaxError as e:
        return False, f"SyntaxError en línea {e.lineno}: {e.msg}"


if __name__ == "__main__":
    print(json.dumps(
        benchmark_self_repair(
            "Escribe una función en Python que calcule el factorial con manejo de errores."
        ),
        indent=2,
    ))
