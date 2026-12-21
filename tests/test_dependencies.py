"""What a fresh clone needs to import."""

import ast
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {"sklearn": "scikit-learn"}  # import name -> package, where they differ


def test_every_package_the_code_imports_is_declared():
    imported = set()
    for path in (ROOT / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                imported |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
    needed = {PACKAGES.get(name, name) for name in imported - sys.stdlib_module_names - {"deadlock_winprob"}}
    declared = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"]

    assert needed == {package.split(">=")[0] for package in declared}


def test_the_commands_and_the_shipped_model_work_without_lightgbm():
    code = """
import sys
sys.modules["lightgbm"] = None  # importing it now fails, as without the OpenMP library
from deadlock_winprob import cli, viewer
viewer.load_model(viewer.DEFAULT_MODEL)
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
