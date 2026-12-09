from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List, Optional
from pydantic import BaseModel, Field

from .models import Message
from ..tools.tasks import TaskItem


class SessionData(BaseModel):
    objective: str
    turn: int = 0
    tasks: List[TaskItem] = Field(default_factory=list)
    messages: List[Message] = Field(default_factory=list)


class SessionStore:
    """Persistencia atómica de sesión en disco para reanudación sin pérdida de estado."""

    def __init__(self, workspace: Path, filename: str = ".asym_session.json"):
        self.path = workspace / filename

    def exists(self) -> bool:
        return self.path.exists()

    def save(self, data: SessionData) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(".tmp")
        tmp_path.write_text(data.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp_path, self.path)

    def load(self) -> Optional[SessionData]:
        if not self.path.exists():
            return None
        try:
            raw = self.path.read_text(encoding="utf-8")
            return SessionData.model_validate_json(raw)
        except Exception:
            return None
