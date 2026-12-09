from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List
from .base import BaseTool


@dataclass
class SkillInfo:
    name: str
    description: str
    path: Path


def _parse_frontmatter(text: str, fallback_name: str) -> tuple[str, str]:
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.DOTALL)
    name = fallback_name
    desc = "Sin descripción."
    if match:
        block = match.group(1)
        for line in block.splitlines():
            if line.startswith("name:"):
                name = line.split(":", 1)[1].strip().strip('"').strip("'")
            elif line.startswith("description:"):
                desc = line.split(":", 1)[1].strip().strip('"').strip("'")
    return name, desc


class SkillRegistry:
    """Descubre skills modulares (*.md) sin inflar el system prompt base."""

    def __init__(self, search_dirs: List[Path]):
        self.skills: Dict[str, SkillInfo] = {}
        for root in search_dirs:
            if not root.exists() or not root.is_dir():
                continue
            for sub in sorted(root.iterdir()):
                if not sub.is_dir():
                    continue
                skill_md = sub / "SKILL.md"
                if skill_md.exists() and skill_md.is_file():
                    text = skill_md.read_text(encoding="utf-8", errors="replace")
                    name, desc = _parse_frontmatter(text, sub.name)
                    self.skills[name] = SkillInfo(name=name, description=desc, path=skill_md)

    def catalog_summary(self) -> str:
        if not self.skills:
            return "(No hay skills cargados)"
        return "\n".join(
            f"- {s.name}: {s.description}" for s in self.skills.values()
        )


class ReadSkillTool(BaseTool):
    def __init__(self, registry: SkillRegistry):
        self.registry = registry

    @property
    def name(self) -> str:
        return "read_skill"

    @property
    def description(self) -> str:
        return (
            "Carga las instrucciones especializadas (SKILL.md) de un dominio específico "
            "antes de empezar a trabajar en él."
        )

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "skill_name": {
                    "type": "string",
                    "description": "Nombre exacto del skill del catálogo (ej. 'web-dev').",
                },
            },
            "required": ["skill_name"],
        }

    async def execute(self, skill_name: str, **kwargs) -> str:
        info = self.registry.skills.get(skill_name)
        if not info:
            avail = ", ".join(self.registry.skills.keys()) or "ninguno"
            return f"ERROR: Skill '{skill_name}' no encontrado. Disponibles: {avail}"
        content = info.path.read_text(encoding="utf-8", errors="replace")
        return f"--- SKILL: {info.name} ({info.path}) ---\n{content}"
