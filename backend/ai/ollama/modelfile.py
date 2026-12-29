"""Reads the few Modelfile facts that Ollama's `show` does not return as fields."""

import json
import re
from pathlib import PurePosixPath, PureWindowsPath

_BLOB = re.compile(r"^sha256-([0-9a-f]{64})$")
_DIRECTIVE = re.compile(r"^(FROM|ADAPTER|RENDERER|PARSER)\s+(.+?)\s*$")


def _outside_blocks(modelfile: str):
    """Yields lines that are not inside a triple-quoted block, where prompt text could look
    like a directive."""
    inside = False
    for line in modelfile.splitlines():
        was_inside = inside
        if line.count('"""') % 2:
            inside = not inside
        if not was_inside:
            yield line


def parse_modelfile(modelfile: str) -> dict:
    """Returns weight and adapter blob digests, and the renderer and parser names."""
    found = {"weights": [], "adapters": [], "renderer": "", "parser": ""}
    for line in _outside_blocks(modelfile):
        match = _DIRECTIVE.match(line)
        if not match:
            continue
        directive, value = match.groups()
        value = value.strip('"')
        if directive in ("RENDERER", "PARSER"):
            found[directive.lower()] = value
            continue
        # The path is the Ollama host's own, so it may be a Windows path.
        path = PureWindowsPath(value) if "\\" in value else PurePosixPath(value)
        if blob := _BLOB.match(path.name):
            found["weights" if directive == "FROM" else "adapters"].append(blob[1])
    return found


def _quote(text: str) -> str:
    return f'"""{text}"""' if "\n" in text or '"' in text else json.dumps(text, ensure_ascii=False)


def render_modelfile(sources: list[str], system="", template="", parameters=None, renderer="", parser=""):
    lines = [f"FROM {source}" for source in sources]
    if template:
        lines.append(f"TEMPLATE {_quote(template)}")
    if renderer:
        lines.append(f"RENDERER {renderer}")
    if parser:
        lines.append(f"PARSER {parser}")
    if system:
        lines.append(f"SYSTEM {_quote(system)}")
    for key, value in (parameters or {}).items():
        for item in value if isinstance(value, list) else [value]:
            lines.append(f"PARAMETER {key} {_quote(item) if isinstance(item, str) else item}")
    return "\n".join(lines) + "\n"


def parse_parameters(text: str) -> dict:
    """Turns `show`'s parameter table into a dictionary. Repeated `stop` lines become a list."""
    result: dict = {}
    for line in (text or "").splitlines():
        key, _, raw = line.strip().partition(" ")
        raw = raw.strip()
        if not key or not raw:
            continue
        try:
            value = json.loads(raw)
        except ValueError:
            value = raw
        if key == "stop":
            result.setdefault("stop", []).append(str(value))
        else:
            result[key] = value
    return result
