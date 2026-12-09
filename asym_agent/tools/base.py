from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional
from ..core.models import ToolDefinition


class BaseTool(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        pass

    @property
    @abstractmethod
    def description(self) -> str:
        pass

    @property
    @abstractmethod
    def parameters(self) -> Dict[str, Any]:
        pass

    def get_definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=self.name,
            description=self.description,
            parameters=self.parameters,
        )

    @abstractmethod
    async def execute(self, **kwargs) -> str:
        pass


class ToolRegistry:
    def __init__(self):
        self._tools: Dict[str, BaseTool] = {}

    def register(self, tool: BaseTool) -> None:
        self._tools[tool.name] = tool

    def get_definitions(self) -> List[ToolDefinition]:
        return [t.get_definition() for t in self._tools.values()]

    async def dispatch(self, name: str, args: Dict[str, Any]) -> str:
        tool = self._tools.get(name)
        if not tool:
            return f"ERROR: Herramienta '{name}' no existe en el registro."
        if "_raw_malformed" in args:
            return (
                f"ERROR: Argumentos JSON malformados o truncados para '{name}': {args['_raw_malformed'][:200]}... "
                "Si estabas escribiendo un archivo largo y se cortó por longitud, usa 'delegate_task(output_path=...)' "
                "o escribe una base corta con 'write_file' y añade secciones con 'edit_file'."
            )
        try:
            return await tool.execute(**args)
        except Exception as e:
            return f"ERROR ejecutando '{name}': {type(e).__name__}: {e}"
