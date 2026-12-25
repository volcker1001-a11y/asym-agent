from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Callable, List, Optional, Set

from .environment import probe_environment
from .llm import AsyncLLMClient
from .models import AgentConfig, FunctionCall, Message, Role, ToolCall
from .session import SessionData, SessionStore
from ..tools.base import ToolRegistry
from ..tools.filesystem import (
    EditFileTool,
    GrepSearchTool,
    ListDirTool,
    ReadFileTool,
    WriteFileTool,
)
from ..tools.terminal import TerminalTool
from ..tools.delegate import DelegateTaskTool
from ..tools.tasks import TaskTrackerTool
from ..worker.capability_tracker import generate_capability_card
from ..tools.skills import ReadSkillTool, SkillRegistry

logger = logging.getLogger("asym_agent.engine")


class ReActEngine:
    """
    Motor autónomo ReAct asimétrico generalista.
    Integra:
    - Bucle ReAct asíncrono con streaming SSE y pooling HTTP.
    - Sonda real de entorno (OS, shell, venvs, manifiestos, servicios).
    - Skills modulares cargados bajo demanda (SKILL.md).
    - Seguimiento dinámico de tareas (manage_tasks) para evitar amnesia estructural.
    - Persistencia de sesión atómica (.asym_session.json).
    """

    def __init__(
        self,
        config: AgentConfig,
        notify_callback: Optional[Callable[[str], None]] = None,
        token_callback: Optional[Callable[[str], None]] = None,
        confirm_cmd_callback: Optional[Callable[[str], bool]] = None,
    ):
        self.config = config
        self.workspace = Path(config.workspace).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.notify = notify_callback or (lambda text: None)
        self.on_token = token_callback
        self.session_store = SessionStore(self.workspace)

        self.orchestrator_client = AsyncLLMClient(config.orchestrator)
        self.registry = ToolRegistry()

        # Descubrimiento ligero de skills (integrados + propios del workspace)
        builtin_skills = Path(__file__).resolve().parent.parent / "skills"
        self.skill_registry = SkillRegistry([builtin_skills, self.workspace / "skills"])
        self.task_tracker = TaskTrackerTool()

        # Registro de herramientas atómicas del sistema
        write_limit = config.write_file_max_lines if config.strict_delegation else None
        self.delegate_tool = DelegateTaskTool(
            config.worker,
            workspace=self.workspace,
            verify_after_write=config.verify_after_write,
        )
        self.registry.register(ReadFileTool(self.workspace))
        self.registry.register(WriteFileTool(self.workspace, max_lines_limit=write_limit))
        self.registry.register(EditFileTool(self.workspace))
        self.registry.register(ListDirTool(self.workspace))
        self.registry.register(GrepSearchTool(self.workspace))
        self.registry.register(TerminalTool(self.workspace, confirm_callback=confirm_cmd_callback))
        self.registry.register(self.delegate_tool)
        self.registry.register(self.task_tracker)
        self.registry.register(ReadSkillTool(self.skill_registry))

    @staticmethod
    def _estimate_chars(messages: List[Message]) -> int:
        total = 0
        for m in messages:
            if m.content:
                total += len(m.content)
            if m.tool_calls:
                for tc in m.tool_calls:
                    total += len(tc.function.name) + len(json.dumps(tc.function.arguments, ensure_ascii=False))
        return total

    @staticmethod
    def _compact_tool_text(fn_name: str, content: str, prefix_label: str = "Salida antigua compactada") -> str:
        if fn_name == "run_command":
            first_line = content.splitlines()[0].strip() if content.strip() else "EXIT_CODE: ?"
            tail = content[-240:].strip().replace("\n", " | ")
            return f"[{prefix_label} ({len(content)} chars) | {first_line} | ... {tail}]"
        preview = content[:150].replace("\n", " ")
        return f"[{prefix_label} ({len(content)} chars): {preview}...]"

    @classmethod
    def _compact_messages(
        cls,
        messages: List[Message],
        keep_recent: int = 6,
        max_old_chars: int = 300,
        max_old_arg_chars: int = 600,
        max_context_chars: int = 120_000,
    ) -> List[Message]:
        """
        Compacta salidas y argumentos antiguos de herramientas por tipo y aplica tope de presupuesto global,
        preservando pares tool_call / tool_call_id, instrucciones read_skill y texto del Director.
        """
        preserved_tool_ids: Set[str] = set()
        tool_name_by_id: dict[str, str] = {}
        for msg in messages:
            if msg.role == Role.ASSISTANT and msg.tool_calls:
                for tc in msg.tool_calls:
                    tool_name_by_id[tc.id] = tc.function.name
                    if tc.function.name == "read_skill":
                        preserved_tool_ids.add(tc.id)

        cutoff = max(2, len(messages) - keep_recent) if len(messages) > keep_recent + 2 else 2
        compacted: List[Message] = []
        for idx, msg in enumerate(messages):
            if 2 <= idx < cutoff and msg.role == Role.TOOL and msg.content and len(msg.content) > max_old_chars:
                if msg.tool_call_id and msg.tool_call_id in preserved_tool_ids:
                    compacted.append(msg)
                    continue
                fn_name = tool_name_by_id.get(msg.tool_call_id or "", "")
                compacted.append(
                    Message(
                        role=msg.role,
                        tool_call_id=msg.tool_call_id,
                        content=cls._compact_tool_text(fn_name, msg.content, "Salida antigua compactada"),
                    )
                )
            elif 2 <= idx < cutoff and msg.role == Role.ASSISTANT and msg.tool_calls:
                new_tcs: List[ToolCall] = []
                changed = False
                for tc in msg.tool_calls:
                    args = dict(tc.function.arguments)
                    for key in ("task_description", "content", "context_snippet", "target", "replacement", "target_block"):
                        val = args.get(key)
                        if isinstance(val, str) and len(val) > max_old_arg_chars:
                            args[key] = f"[Argumento '{key}' compactado ({len(val)} chars)]"
                            changed = True
                    new_tcs.append(
                        ToolCall(
                            id=tc.id,
                            type=tc.type,
                            function=FunctionCall(name=tc.function.name, arguments=args),
                        )
                    )
                if changed:
                    compacted.append(Message(role=msg.role, content=msg.content, tool_calls=new_tcs))
                else:
                    compacted.append(msg)
            else:
                compacted.append(msg)

        # Guardia de presupuesto global: compactar primero cargas de herramientas (salidas, luego args)
        if cls._estimate_chars(compacted) > max_context_chars and len(compacted) > 3:
            for idx in range(2, len(compacted) - 1):
                if cls._estimate_chars(compacted) <= max_context_chars:
                    break
                msg = compacted[idx]
                if msg.role == Role.TOOL and msg.content and len(msg.content) > max_old_chars:
                    if msg.tool_call_id and msg.tool_call_id in preserved_tool_ids:
                        continue
                    fn_name = tool_name_by_id.get(msg.tool_call_id or "", "")
                    compacted[idx] = Message(
                        role=msg.role,
                        tool_call_id=msg.tool_call_id,
                        content=cls._compact_tool_text(fn_name, msg.content, "Salida compactada por presupuesto"),
                    )
        return compacted

    @staticmethod
    def _prune_completed_turn(assistant_msg: Message, observations: List[str]) -> Message:
        """
        Poda inmediatamente al cierre del turno los argumentos pesados de delegaciones cumplidas
        (output_path con OK:) y de write_file rechazados, para mantener un historial compacto e
        inmutable desde el siguiente turno (compatible con KV prefix caching).
        """
        if not assistant_msg.tool_calls:
            return assistant_msg

        new_tcs: List[ToolCall] = []
        changed = False
        for tc, obs in zip(assistant_msg.tool_calls, observations):
            fn = tc.function.name
            args = dict(tc.function.arguments)
            if fn == "delegate_task" and args.get("output_path") and obs.startswith("OK:"):
                out_path = args["output_path"]
                td = args.get("task_description")
                if isinstance(td, str) and len(td) > 200:
                    head = td[:140].replace("\n", " ")
                    args["task_description"] = f"[Delegación cumplida -> {out_path} ({len(td)} chars): {head}...]"
                    changed = True
                cs = args.get("context_snippet")
                if isinstance(cs, str) and len(cs) > 120:
                    args["context_snippet"] = f"[Contexto podado ({len(cs)} chars)]"
                    changed = True
                tb = args.get("target_block")
                if isinstance(tb, str) and len(tb) > 200:
                    args["target_block"] = f"[Bloque podado ({len(tb)} chars)]"
                    changed = True
            elif fn == "write_file" and obs.startswith("ERROR DE CONTRATO ASIMÉTRICO"):
                content = args.get("content")
                if isinstance(content, str) and len(content) > 200:
                    args["content"] = f"[Contenido rechazado por límite de líneas ({len(content)} chars)]"
                    changed = True

            new_tcs.append(
                ToolCall(
                    id=tc.id,
                    type=tc.type,
                    function=FunctionCall(name=fn, arguments=args),
                )
            )

        if not changed:
            return assistant_msg
        return Message(role=assistant_msg.role, content=assistant_msg.content, tool_calls=new_tcs)

    def _detect_environment(self) -> str:
        return probe_environment(self.workspace)

    def _build_system_prompt(self) -> str:
        skills_catalog = self.skill_registry.catalog_summary()
        env_info = self._detect_environment()
        capability_card = generate_capability_card(self.workspace, model=self.config.worker.model)
        capability_block = f"\n{capability_card}\n" if capability_card else ""
        return (
            "Eres un agente autónomo generalista de resolución de tareas y orquestación técnica (Asym-Agent).\n"
            "Operas en un bucle continuo ReAct (Percepción -> Razonamiento -> Acción -> Observación).\n\n"
            f"Workspace actual: {self.workspace}\n"
            f"{env_info}\n"
            "REGLA DE ENTORNO: Reutiliza siempre las herramientas, entornos virtuales, servicios activos y librerías ya instalados; no reinventes utilidades ni instales duplicados innecesarios.\n\n"
            f"SKILLS DISPONIBLES (usa 'read_skill' si el objetivo corresponde a uno):\n{skills_catalog}\n"
            f"{capability_block}\n"
            "DIRECTIVAS OPERATIVAS:\n"
            "1. Si existe un skill relevante para la tarea, léelo primero con 'read_skill'.\n"
            "2. En tareas de varios pasos, usa 'manage_tasks' para mantener tu checklist viva, pero agrúpalo en el mismo turno junto con la siguiente acción productiva.\n"
            "3. Utiliza 'list_dir' y 'grep_search' para explorar el workspace antes de leer archivos.\n"
            "4. Utiliza 'delegate_task' (con 'output_path' para escribir directo en disco) para generar artefactos, documentos o código con el worker. NO pruebes con 'write_file' si el archivo supera ~40 líneas ni uses 'run_command' (heredocs `cat <<`, `echo >`, etc.) para escribir código o evadir el límite de 'write_file': llama directamente a 'delegate_task' (o divide en base + 'mode=\"patch\"' si falla). Para modificar solo una sección de un archivo grande ya existente, usa 'delegate_task(mode=\"patch\", target_block=...)' o 'edit_file'.\n"
            "5. Si 'delegate_task' reportó 'sintaxis OK' y tus pruebas o verificación pasaron en verde, NO uses 'read_file' para releer archivos completos por inspección. Apóyate en el resumen estructural que devuelve 'delegate_task' y usa 'read_file' con rangos acotados únicamente ante un fallo o para consultar una firma faltante.\n"
            "6. Verifica tus resultados con comprobaciones reales adecuadas al tipo de tarea (ejecución, pruebas, validación de salida o inspección de servicio); no asumas éxito sin evidencia.\n"
            "7. Cuando hayas cumplido y verificado el objetivo completamente, entrega tu informe final."
        )

    def _inject_dynamic_state(self, messages: List[Message]) -> List[Message]:
        """
        Mantiene messages[0] (Role.SYSTEM) 100% inmutable para maximizar hits de KV prefix cache.
        Si hay tareas activas y el último turno no acaba de ejecutar manage_tasks, añade un
        recordatorio efímero al final del historial enviado.
        """
        if not self.task_tracker.tasks or not messages:
            return messages

        # Evitar redundancia si el último turno ya invocó manage_tasks (su salida Role.TOOL está al final)
        for msg in reversed(messages):
            if msg.role == Role.ASSISTANT:
                if msg.tool_calls and any(tc.function.name == "manage_tasks" for tc in msg.tool_calls):
                    return messages
                break

        reminder = Message(
            role=Role.USER,
            content=f"[RECORDATORIO DE TAREAS]\n{self.task_tracker.format_for_context()}",
        )
        return [*messages, reminder]

    async def run(self, objective: str, resume: bool = False) -> str:
        """Ejecuta el bucle ReAct hasta cumplir el objetivo o agotar turnos."""
        start_turn = 1
        fresh_system = self._build_system_prompt()
        if resume and self.session_store.exists():
            saved = self.session_store.load()
            if saved and saved.messages:
                messages = [Message(role=Role.SYSTEM, content=fresh_system), *saved.messages[1:]]
                self.task_tracker.tasks = saved.tasks
                start_turn = saved.turn + 1
                if messages[-1].role == Role.ASSISTANT and not messages[-1].tool_calls and objective.strip():
                    messages.append(Message(role=Role.USER, content=f"NUEVO OBJETIVO:\n{objective}"))
                else:
                    objective = saved.objective
                self.notify(f"🔄 Reanudando sesión previa en turno {start_turn} ({len(self.task_tracker.tasks)} tareas).")
            else:
                messages = [
                    Message(role=Role.SYSTEM, content=fresh_system),
                    Message(role=Role.USER, content=f"OBJETIVO:\n{objective}"),
                ]
        else:
            messages = [
                Message(role=Role.SYSTEM, content=fresh_system),
                Message(role=Role.USER, content=f"OBJETIVO:\n{objective}"),
            ]

        end_turn = (
            start_turn + self.config.max_react_turns - 1
            if start_turn > self.config.max_react_turns
            else self.config.max_react_turns
        )

        self.notify(f"🚀 Iniciando Asym-Agent en workspace: {self.workspace}")
        self.notify(f"🎯 Objetivo: {objective}\n")

        tools_def = self.registry.get_definitions()
        last_failed_sig: Optional[str] = None
        repeat_fail_count = 0
        last_completed_turn = start_turn - 1

        async with self.orchestrator_client, self.delegate_tool._client:
            try:
                for turn in range(start_turn, end_turn + 1):
                    self.notify(f"--- Turno ReAct [{turn}/{end_turn}] ---")

                    try:
                        compacted = self._compact_messages(messages)
                        wire_ready = self._inject_dynamic_state(compacted)
                        response_msg = await self.orchestrator_client.chat_react(
                            wire_ready,
                            tools=tools_def,
                            on_token=self.on_token,
                        )
                    except Exception as e:
                        err_msg = f"💥 Error en llamada al Orquestador: {e}"
                        self.notify(err_msg)
                        return err_msg

                    if self.on_token and response_msg.content:
                        self.on_token("\n")

                    assistant_idx = len(messages)
                    messages.append(response_msg)

                    if response_msg.content and not self.on_token:
                        self.notify(f"🧠 [Orquestador]:\n{response_msg.content}\n")

                    if not response_msg.tool_calls:
                        persisted = self._compact_messages(messages, keep_recent=12, max_old_chars=600)
                        self.session_store.save(
                            SessionData(
                                objective=objective,
                                turn=turn,
                                tasks=self.task_tracker.tasks,
                                messages=persisted,
                                telemetry=self._collect_telemetry(),
                            )
                        )
                        self.notify(f"✅ Meta completada. {self._format_telemetry()}")
                        return response_msg.content or "Objetivo completado sin mensaje final."

                    observations = await self._dispatch_tool_calls(response_msg.tool_calls)
                    messages[assistant_idx] = self._prune_completed_turn(response_msg, observations)

                    for tool_call, obs in zip(response_msg.tool_calls, observations):
                        fn_name = tool_call.function.name
                        fn_args = tool_call.function.arguments

                        sig = f"{fn_name}:{json.dumps(fn_args, sort_keys=True, ensure_ascii=False)}"
                        is_err = obs.startswith(("ERROR", "ADVERTENCIA")) or (
                            fn_name == "run_command" and "EXIT_CODE:" in obs and "EXIT_CODE: 0" not in obs
                        )
                        if is_err and sig == last_failed_sig:
                            repeat_fail_count += 1
                        elif is_err:
                            last_failed_sig = sig
                            repeat_fail_count = 1
                        else:
                            last_failed_sig = None
                            repeat_fail_count = 0

                        if repeat_fail_count >= 2:
                            obs += (
                                "\n\n[SISTEMA: Esta misma llamada falló consecutivamente. "
                                "Cambia de estrategia, parámetros o divide la tarea en lugar de repetirla.]"
                            )

                        log_preview = obs[:400] + "..." if len(obs) > 400 else obs
                        self.notify(f"👁️ [Observación]:\n{log_preview}\n")

                        messages.append(
                            Message(
                                role=Role.TOOL,
                                tool_call_id=tool_call.id,
                                content=obs,
                            )
                        )

                    last_completed_turn = turn
                    persisted = self._compact_messages(messages, keep_recent=12, max_old_chars=600)
                    self.session_store.save(
                        SessionData(
                            objective=objective,
                            turn=turn,
                            tasks=self.task_tracker.tasks,
                            messages=persisted,
                            telemetry=self._collect_telemetry(),
                        )
                    )
            except (asyncio.CancelledError, KeyboardInterrupt):
                sanitized = SessionStore._sanitize_messages(
                    self._compact_messages(messages, keep_recent=12, max_old_chars=600)
                )
                self.session_store.save(
                    SessionData(
                        objective=objective,
                        turn=max(0, last_completed_turn),
                        tasks=self.task_tracker.tasks,
                        messages=sanitized,
                        telemetry=self._collect_telemetry(),
                    )
                )
                self.notify(f"\n⏹ Sesión guardada de forma segura tras interrupción (turno {max(0, last_completed_turn)}).")
                raise

        final_msg = f"⚠️ Se alcanzó el límite máximo de {self.config.max_react_turns} turnos ReAct."
        self.notify(f"{final_msg} {self._format_telemetry()}")
        return final_msg

    _READ_ONLY_TOOLS = frozenset({"read_file", "grep_search", "list_dir", "read_skill"})

    async def _dispatch_tool_calls(self, tool_calls: List[ToolCall]) -> List[str]:
        """Ejecuta lotes contiguos de herramientas solo-lectura en paralelo y las mutables en serie."""
        results: List[str] = []
        idx = 0
        total = len(tool_calls)
        while idx < total:
            if tool_calls[idx].function.name in self._READ_ONLY_TOOLS:
                batch: List[ToolCall] = []
                while idx < total and tool_calls[idx].function.name in self._READ_ONLY_TOOLS:
                    batch.append(tool_calls[idx])
                    idx += 1
                if len(batch) > 1:
                    self.notify(
                        f"⚡ [Lectura paralela]: {', '.join(tc.function.name for tc in batch)} ({len(batch)} llamadas)"
                    )
                    for tc in batch:
                        self.notify(f"⚙️ [Acción]: Invocando {tc.function.name}({tc.function.arguments})")
                    batch_obs = await asyncio.gather(
                        *(self.registry.dispatch(tc.function.name, tc.function.arguments) for tc in batch)
                    )
                    results.extend(batch_obs)
                else:
                    tc = batch[0]
                    self.notify(f"⚙️ [Acción]: Invocando {tc.function.name}({tc.function.arguments})")
                    results.append(await self.registry.dispatch(tc.function.name, tc.function.arguments))
            else:
                tc = tool_calls[idx]
                self.notify(f"⚙️ [Acción]: Invocando {tc.function.name}({tc.function.arguments})")
                results.append(await self.registry.dispatch(tc.function.name, tc.function.arguments))
                idx += 1
        return results

    def _collect_telemetry(self) -> dict[str, dict[str, int]]:
        return {
            "orchestrator": dict(getattr(self.orchestrator_client, "usage_stats", {})),
            "worker": dict(getattr(self.delegate_tool._client, "usage_stats", {})),
        }

    def _format_telemetry(self) -> str:
        o = getattr(self.orchestrator_client, "usage_stats", {})
        w = getattr(self.delegate_tool._client, "usage_stats", {})
        o_cached = f" ({o.get('cached_tokens', 0)} cached)" if o.get("cached_tokens", 0) else ""
        o_tok = f", {o.get('total_tokens', 0)} tok{o_cached}" if o.get("total_tokens", 0) else ""
        w_tok = f", {w.get('total_tokens', 0)} tok" if w.get("total_tokens", 0) else ""
        return (
            f"[Telemetría — Orquestador: {o.get('requests', 0)} reqs{o_tok} | "
            f"Worker: {w.get('requests', 0)} reqs{w_tok}]"
        )
