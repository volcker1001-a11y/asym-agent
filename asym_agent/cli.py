from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

from .core.engine import ReActEngine
from .core.models import AgentConfig, ModelEndpoint


def _load_dotenv(dotenv_path: Path = Path(".env")) -> None:
    """Carga variables desde .env sin sobreescribir las ya definidas en el entorno."""
    if not dotenv_path.exists() or not dotenv_path.is_file():
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _preparse_workspace(argv: list[str]) -> Path:
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--workspace", "-w", type=str, default=".")
    known, _ = pre.parse_known_args(argv)
    return Path(known.workspace).resolve()


def parse_args():
    parser = argparse.ArgumentParser(
        description="Asym-Agent: Autonomous ReAct Agent with Asymmetric Orchestrator-Worker Delegation."
    )
    subparsers = parser.add_subparsers(dest="command")

    run_parser = subparsers.add_parser("run", help="Ejecuta un objetivo autónomo en el workspace.")
    run_parser.add_argument("objective", type=str, help="Objetivo a realizar por el agente.")
    run_parser.add_argument("--workspace", "-w", type=str, default=".", help="Directorio de trabajo.")
    run_parser.add_argument("--max-turns", "-m", type=int, default=15, help="Límite de turnos ReAct.")
    run_parser.add_argument("--orch-model", type=str, default=os.getenv("ORCH_MODEL", "deepseek-chat"))
    run_parser.add_argument("--orch-url", type=str, default=os.getenv("ORCH_BASE_URL", "https://api.deepseek.com/v1"))
    run_parser.add_argument("--orch-key", type=str, default=os.getenv("DEEPSEEK_API_KEY", ""))
    run_parser.add_argument("--worker-model", type=str, default=os.getenv("WORKER_MODEL", "qwen2.5-coder:7b"))
    run_parser.add_argument("--worker-url", type=str, default=os.getenv("WORKER_BASE_URL", "http://localhost:11434/v1"))
    run_parser.add_argument("--worker-key", type=str, default=os.getenv("WORKER_API_KEY", "ollama"))
    run_parser.add_argument("--yes", "-y", action="store_true", help="Auto-aprobar comandos de terminal sin pedir confirmación.")
    run_parser.add_argument("--resume", "-r", action="store_true", help="Reanudar la última sesión guardada en el workspace.")
    run_parser.add_argument("--no-verify", action="store_true", help="Omitir verificación automática de suite tras cada delegación.")

    return parser.parse_args()


def _ask_confirm(command: str) -> bool:
    ans = input(f"\n⚠️ ¿Ejecutar comando en terminal? `{command}` [s/N]: ").strip().lower()
    return ans in ("s", "si", "y", "yes")


async def run_cli():
    ws = _preparse_workspace(sys.argv[1:])
    _load_dotenv(ws / ".env")
    _load_dotenv(Path(".env"))
    args = parse_args()
    if not args.command or args.command != "run":
        print("Uso: asym-agent run \"Tu objetivo aquí\"")
        sys.exit(1)

    config = AgentConfig(
        orchestrator=ModelEndpoint(
            model=args.orch_model,
            base_url=args.orch_url,
            api_key=args.orch_key,
            temperature=0.2,
        ),
        worker=ModelEndpoint(
            model=args.worker_model,
            base_url=args.worker_url,
            api_key=args.worker_key,
            temperature=0.1,
            timeout=300.0,
        ),
        workspace=args.workspace,
        max_react_turns=args.max_turns,
        verify_after_write=not args.no_verify,
    )

    engine = ReActEngine(
        config,
        notify_callback=lambda msg: print(msg, flush=True),
        token_callback=lambda tok: print(tok, end="", flush=True),
        confirm_cmd_callback=None if args.yes else _ask_confirm,
    )
    result = await engine.run(args.objective, resume=args.resume)
    print("\n" + "=" * 50)
    print("RESULTADO FINAL:")
    print(result)


def main():
    try:
        asyncio.run(run_cli())
    except KeyboardInterrupt:
        print("\n⏹ Proceso interrumpido por el usuario.")
        sys.exit(0)


if __name__ == "__main__":
    main()
