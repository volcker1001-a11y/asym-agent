"""
Verifica que toda variable de entorno usada en el código esté declarada
en .env.example. Artefacto de Qwen 4 Ultra (mesa redonda, 8 dic 2026).
"""
import re
import sys
from pathlib import Path


def check_env() -> int:
    env_example = Path(".env.example")
    if not env_example.exists():
        print("Falta .env.example")
        return 1

    with open(env_example, "r", encoding="utf-8") as f:
        example_vars = {
            line.split("=")[0].strip()
            for line in f
            if "=" in line and not line.startswith("#")
        }

    # Buscar variables os.environ.get / os.getenv en el código
    code_vars = set()
    for py_file in Path("asym_agent").rglob("*.py"):
        with open(py_file, "r", encoding="utf-8") as f:
            content = f.read()
            matches = re.findall(r"os\.(?:getenv|environ\.get)\(['\"]([^'\"]+)['\"]", content)
            code_vars.update(matches)

    os_system_vars = {"PATH", "COMSPEC", "SHELL", "HOME", "USER", "VIRTUAL_ENV"}
    missing_in_example = code_vars - example_vars - os_system_vars
    if missing_in_example:
        print(f"ERROR: Variables de entorno usadas en código pero faltantes en .env.example: {missing_in_example}")
        return 1

    print("OK: .env.example está sincronizado con el código.")
    return 0


if __name__ == "__main__":
    sys.exit(check_env())
