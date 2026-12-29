import json
import re
from pathlib import Path
from typing import Dict, List, Optional

from common.config_loader import get

LOCATORS_DIR = Path(__file__).resolve().parent.parent / "locators"

_locator_cache: Dict[str, Dict[str, List[str]]] = {}


def _load_platform_locators(platform: str) -> Dict[str, List[str]]:
    if platform in _locator_cache:
        return _locator_cache[platform]

    locator_file = LOCATORS_DIR / f"{platform}_locators.txt"
    locators: Dict[str, List[str]] = {}

    if locator_file.exists():
        with locator_file.open("r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.rstrip("\n")
                if not line.strip() or line.strip().startswith("#"):
                    continue
                if "=" not in line:
                    continue
                name, expression = line.split("=", 1)
                name = name.strip()
                expression = expression.strip()
                if name and expression:
                    locators.setdefault(name, []).append(expression)

    _locator_cache[platform] = locators
    return locators


def _save_platform_locators(platform: str, locators: Dict[str, List[str]]):
    locator_file = LOCATORS_DIR / f"{platform}_locators.txt"
    lines = []
    for name, expressions in locators.items():
        for expression in expressions:
            lines.append(f"{name} = {expression}")
    with locator_file.open("w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    _locator_cache[platform] = locators


def _expression_in_locators(platform: str, expression: str) -> bool:
    locators = _load_platform_locators(platform)
    for exprs in locators.values():
        if expression in exprs:
            return True
    return False


def _locator_names_for_expression(platform: str, expression: str) -> List[str]:
    locators = _load_platform_locators(platform)
    names = []
    for name, exprs in locators.items():
        if expression in exprs:
            names.append(name)
    return names


def apply_auto_correct():
    print("[INFO] auto_correct_locator: Gemini vision fallback and changed_locators removed. Locator auto-correct is disabled.", flush=True)


def eval_locator(page, expression: str):
    namespace = {"page": page, "re": re}
    return eval(expression, {"__builtins__": {}}, namespace)


def get_locator_expressions(platform: str, name: str) -> Optional[List[str]]:
    locators = _load_platform_locators(platform)
    return locators.get(name)


def resolve_locator(page, platform: str, name: str, purpose: str = "", optional: bool = False):
    expressions = get_locator_expressions(platform, name)
    if not expressions:
        if optional:
            return None
        raise RuntimeError(f"Locator '{name}' not found for platform '{platform}'")

    for expression in expressions:
        try:
            locator = eval_locator(page, expression)
            if locator.count() > 0:
                return locator
        except Exception as eval_err:
            if not optional:
                print(f"[WARNING] Locator '{name}' expression failed: {eval_err}", flush=True)

    if optional:
        return None

    raise RuntimeError(f"Locator '{name}' could not be resolved (all expressions failed)")


def get_locator_expression(platform: str, name: str) -> Optional[List[str]]:
    return get_locator_expressions(platform, name)
