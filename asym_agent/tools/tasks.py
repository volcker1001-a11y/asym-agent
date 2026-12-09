from __future__ import annotations

from typing import Any, Dict, List
from pydantic import BaseModel
from .base import BaseTool


class TaskItem(BaseModel):
    id: str
    title: str
    status: str = "pending"  # pending | in_progress | completed | blocked


class TaskTrackerTool(BaseTool):
    """
    Mantiene una lista dinámica de subtareas para evitar la amnesia estructural
    en ejecuciones largas (e.g., recordar enlazar assets o correr pruebas al final).
    """

    def __init__(self, initial_tasks: List[TaskItem] | None = None):
        self.tasks: List[TaskItem] = list(initial_tasks or [])

    @property
    def name(self) -> str:
        return "manage_tasks"

    @property
    def description(self) -> str:
        return (
            "Crea, actualiza o reemplaza tu lista de tareas dinámica para mantener el control "
            "de pasos pendientes, en progreso y completados sin olvidar integraciones."
        )

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["set", "update", "list"],
                    "description": "'set' reemplaza toda la lista; 'update' actualiza el estado de un id; 'list' muestra las tareas.",
                },
                "tasks": {
                    "type": "array",
                    "description": "Requerido para 'set'. Lista de objetos {id, title, status}.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "title": {"type": "string"},
                            "status": {"type": "string", "enum": ["pending", "in_progress", "completed", "blocked"]},
                        },
                        "required": ["id", "title"],
                    },
                },
                "task_id": {"type": "string", "description": "Requerido para 'update'."},
                "status": {
                    "type": "string",
                    "enum": ["pending", "in_progress", "completed", "blocked"],
                    "description": "Nuevo estado para 'update'.",
                },
            },
            "required": ["action"],
        }

    def format_for_context(self) -> str:
        if not self.tasks:
            return "(Sin tareas registradas aún)"
        icons = {
            "pending": "[ ]",
            "in_progress": "[~]",
            "completed": "[x]",
            "blocked": "[!]",
        }
        return "\n".join(
            f"{icons.get(t.status, '[ ]')} {t.id}: {t.title} ({t.status})"
            for t in self.tasks
        )

    async def execute(
        self,
        action: str,
        tasks: List[Dict[str, Any]] | None = None,
        task_id: str | None = None,
        status: str | None = None,
        **kwargs,
    ) -> str:
        if action == "set":
            if tasks is None:
                return "ERROR: 'tasks' es requerido para action='set'."
            self.tasks = [
                TaskItem(
                    id=str(t["id"]),
                    title=str(t["title"]),
                    status=str(t.get("status", "pending")),
                )
                for t in tasks
            ]
            return f"OK: Lista de tareas actualizada ({len(self.tasks)} tareas):\n{self.format_for_context()}"

        if action == "update":
            if not task_id or not status:
                return "ERROR: 'task_id' y 'status' son requeridos para action='update'."
            for t in self.tasks:
                if t.id == task_id:
                    t.status = status
                    return f"OK: Tarea '{task_id}' -> {status}.\n{self.format_for_context()}"
            return f"ERROR: No existe la tarea '{task_id}'."

        if action == "list":
            return self.format_for_context()

        return f"ERROR: Acción desconocida '{action}'."
