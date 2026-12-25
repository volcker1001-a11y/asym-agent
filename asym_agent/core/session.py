from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from .models import Message, Role
from ..tools.tasks import TaskItem

logger = logging.getLogger(__name__)


class SessionData(BaseModel):
    objective: str
    turn: int = 0
    tasks: List[TaskItem] = Field(default_factory=list)
    messages: List[Message] = Field(default_factory=list)
    telemetry: Dict[str, Any] = Field(default_factory=dict)


class SessionStore:
    """Persistencia atómica de sesión en disco para reanudación sin pérdida de estado."""

    def __init__(self, workspace: Path, filename: str = ".asym_session.json"):
        self.path = workspace / filename

    def exists(self) -> bool:
        return self.path.exists()

    def save(self, data: SessionData) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.path.parent),
            prefix=f".{self.path.name}.",
            suffix=".tmp",
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(data.model_dump_json(indent=2))
            os.replace(tmp_path, self.path)
        except Exception:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    @staticmethod
    def _sanitize_messages(messages: List[Message]) -> List[Message]:
        """Elimina un turno final incompleto si un assistant.tool_calls quedó sin respuestas Role.TOOL."""
        if not messages:
            return messages
        cleaned = list(messages)
        # Buscar si el último mensaje assistant con tool_calls tiene todas sus respuestas
        last_assistant_idx = None
        for idx in range(len(cleaned) - 1, -1, -1):
            if cleaned[idx].role == Role.ASSISTANT:
                last_assistant_idx = idx
                break
        if last_assistant_idx is not None and cleaned[last_assistant_idx].tool_calls:
            expected_ids = {tc.id for tc in cleaned[last_assistant_idx].tool_calls}
            answered_ids = {
                m.tool_call_id
                for m in cleaned[last_assistant_idx + 1 :]
                if m.role == Role.TOOL and m.tool_call_id
            }
            if not expected_ids.issubset(answered_ids):
                logger.warning("Sesión previa contenía tool_calls sin respuesta completa; recortando turno incompleto.")
                cleaned = cleaned[:last_assistant_idx]
        return cleaned

    def load(self) -> Optional[SessionData]:
        if not self.path.exists():
            return None
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = SessionData.model_validate_json(raw)
            data.messages = self._sanitize_messages(data.messages)
            return data
        except Exception as exc:
            logger.warning("No se pudo cargar la sesión desde %s: %s", self.path, exc)
            return None
