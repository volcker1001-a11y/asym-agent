from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, List, Optional

from .llm import AsyncLLMClient
from .models import AgentConfig, Message, Role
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
    - Bucle ReAct asíncrono con streaming SSE.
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
        self.registry.register(ReadFileTool(self.workspace))
        self.registry.register(WriteFileTool(self.workspace, max_lines_limit=write_limit))
        self.registry.register(EditFileTool(self.workspace))
        self.registry.register(ListDirTool(self.workspace))
        self.registry.register(GrepSearchTool(self.workspace))
        self.registry.register(TerminalTool(self.workspace, confirm_callback=confirm_cmd_callback))
        self.registry.register(DelegateTaskTool(config.worker, workspace=self.workspace, verify_after_write=True))
        self.registry.register(self.task_tracker)
        self.registry.register(ReadSkillTool(self.skill_registry))

    @staticmethod
    def _compact_messages(messages: List[Message], keep_recent: int = 6, max_old_chars: int = 300) -> List[Message]:
        """
        Compacta salidas antiguas de herramientas para evitar crecimiento descontrolado del contexto,
        manteniendo intactos los pares tool_call / tool_call_id exigidos por las APIs OpenAI-compatible.
        """
        if len(messages) <= keep_recent + 2:
            return messages
        cutoff = len(messages) - keep_recent
        compacted: List[Message] = []
        for idx, msg in enumerate(messages):
            if 2 <= idx < cutoff and msg.role == Role.TOOL and msg.content and len(msg.content) > max_old_chars:
                preview = msg.content[:150].replace("\n", " ")
                compacted.append(
                    Message(
                        role=msg.role,
                        tool_call_id=msg.tool_call_id,
                        content=f"[Salida antigua compactada ({len(msg.content)} chars): {preview}...]",
                    )
                )
            else:
                compacted.append(msg)
        return compacted

    def _build_system_prompt(self) -> str:
        skills_catalog = self.skill_registry.catalog_summary()
        capability_card = generate_capability_card(self.workspace)
        capability_block = f"\n{capability_card}\n" if capability_card else ""
        return (
            "Eres un agente autónomo generalista de ingeniería de software y orquestación técnica (Asym-Agent).\n"
            "Operas en un bucle continuo ReAct (Percepción -> Razonamiento -> Acción -> Observación).\n\n"
            f"Workspace actual: {self.workspace}\n\n"
            f"SKILLS DISPONIBLES (usa 'read_skill' si el objetivo corresponde a uno):\n{skills_catalog}\n"
            f"{capability_block}\n"
            "DIRECTIVAS OPERATIVAS:\n"
            "1. Si existe un skill relevante para la tarea (ej. 'web-dev'), léelo primero con 'read_skill'.\n"
            "2. En tareas de varios pasos, usa 'manage_tasks' para mantener tu checklist viva, pero agrúpalo en el mismo turno junto con la siguiente acción productiva (no gastes un turno solo en actualizar tareas).\n"
            "3. Utiliza 'list_dir' y 'grep_search' para explorar el workspace de forma rápida antes de leer archivos.\n"
            "4. Utiliza 'delegate_task' (con 'output_path' para escribir directo en disco) para generar código, HTML/CSS/JS o tests con el modelo local.\n"
            "5. PROHIBIDO leer por inspección ('read_file') archivos recién creados por 'delegate_task': gasta contexto del Orquestador. En su lugar, verifica ejecutando pruebas ('run_command' con pytest, node, curl). Solo usa 'read_file' con rangos acotados si una prueba falla.\n"
            "6. Utiliza 'edit_file' para correcciones quirúrgicas puntuales sobre fallos concretos.\n"
            "7. Verifica tus resultados con pruebas reales de ejecución; no asumas que algo funciona solo porque el archivo existe.\n"
            "8. Cuando hayas cumplido y verificado el objetivo completamente, entrega tu informe final."
        )

    def _inject_task_state(self, messages: List[Message]) -> List[Message]:
        """Si hay tareas activas, actualiza el system prompt enviado al LLM con la vista actual del checklist."""
        if not self.task_tracker.tasks or not messages or messages[0].role != Role.SYSTEM:
            return messages
        updated_sys = (
            f"{messages[0].content}\n\n"
            f"--- ESTADO ACTUAL DE TAREAS ---\n{self.task_tracker.format_for_context()}"
        )
        return [Message(role=Role.SYSTEM, content=updated_sys), *messages[1:]]

    async def run(self, objective: str, resume: bool = False) -> str:
        """Ejecuta el bucle ReAct hasta cumplir el objetivo o agotar turnos."""
        start_turn = 1
        if resume and self.session_store.exists():
            saved = self.session_store.load()
            if saved and saved.messages:
                messages = saved.messages
                self.task_tracker.tasks = saved.tasks
                start_turn = saved.turn + 1
                objective = saved.objective
                self.notify(f"🔄 Reanudando sesión previa en turno {start_turn} ({len(self.task_tracker.tasks)} tareas).")
            else:
                messages = [
                    Message(role=Role.SYSTEM, content=self._build_system_prompt()),
                    Message(role=Role.USER, content=f"OBJETIVO:\n{objective}"),
                ]
        else:
            messages = [
                Message(role=Role.SYSTEM, content=self._build_system_prompt()),
                Message(role=Role.USER, content=f"OBJETIVO:\n{objective}"),
            ]

        self.notify(f"🚀 Iniciando Asym-Agent en workspace: {self.workspace}")
        self.notify(f"🎯 Objetivo: {objective}\n")

        tools_def = self.registry.get_definitions()

        for turn in range(start_turn, self.config.max_react_turns + 1):
            self.notify(f"--- Turno ReAct [{turn}/{self.config.max_react_turns}] ---")

            try:
                compacted = self._compact_messages(messages)
                wire_ready = self._inject_task_state(compacted)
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
                # Salto de línea tras streaming de tokens
                self.on_token("\n")

            messages.append(response_msg)

            if response_msg.content and not self.on_token:
                self.notify(f"🧠 [Orquestador]:\n{response_msg.content}\n")

            if not response_msg.tool_calls:
                self.session_store.save(
                    SessionData(
                        objective=objective,
                        turn=turn,
                        tasks=self.task_tracker.tasks,
                        messages=messages,
                    )
                )
                self.notify("✅ Meta completada.")
                return response_msg.content or "Objetivo completado sin mensaje final."

            for tool_call in response_msg.tool_calls:
                fn_name = tool_call.function.name
                fn_args = tool_call.function.arguments
                self.notify(f"⚙️ [Acción]: Invocando {fn_name}({fn_args})")

                obs = await self.registry.dispatch(fn_name, fn_args)

                log_preview = obs[:400] + "..." if len(obs) > 400 else obs
                self.notify(f"👁️ [Observación]:\n{log_preview}\n")

                messages.append(
                    Message(
                        role=Role.TOOL,
                        tool_call_id=tool_call.id,
                        content=obs,
                    )
                )

            self.session_store.save(
                SessionData(
                    objective=objective,
                    turn=turn,
                    tasks=self.task_tracker.tasks,
                    messages=messages,
                )
            )

        final_msg = f"⚠️ Se alcanzó el límite máximo de {self.config.max_react_turns} turnos ReAct."
        self.notify(final_msg)
        return final_msg
