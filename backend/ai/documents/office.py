"""Converts office files with a local, headless LibreOffice."""

import os
import shutil
import subprocess
from pathlib import Path

from .blocks import ExtractionError

# A document must not run macros, load linked files from this server, or fetch anything.
_SETTINGS = [
    ("Common/Security/Scripting", "MacroSecurityLevel", "3"),
    ("Common/Security/Scripting", "DisableMacrosExecution", "true"),
    ("Common/Security/Scripting", "DisableActiveContent", "true"),
    ("Common/Security/Scripting", "BlockUntrustedRefererLinks", "true"),
    ("Writer/Content/Update", "Link", "0"),  # never
    ("Calc/Content/Update", "Link", "1"),  # never
]
_PROFILE = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<oor:items xmlns:oor="http://openoffice.org/2001/registry">\n'
    + "".join(
        f'<item oor:path="/org.openoffice.Office.{path}"><prop oor:name="{name}" oor:op="fuse">'
        f"<value>{value}</value></prop></item>\n"
        for path, name, value in _SETTINGS
    )
    + "</oor:items>\n"
)


def convert(source: Path, target: str, work: Path, timeout: int = 300) -> Path:
    """Converts `source` to `target` ("pdf", "docx", ...) and returns the new file in `work`."""
    program = shutil.which("soffice")
    if program is None:
        raise ExtractionError("LibreOffice is not installed on this server, so this file type can't be read.")
    profile, output = work / "profile", work / f"to-{target}"
    settings = profile / "user" / "registrymodifications.xcu"
    if not settings.exists():
        settings.parent.mkdir(parents=True)
        settings.write_text(_PROFILE)
    output.mkdir(exist_ok=True)
    command = [
        program,
        f"-env:UserInstallation={profile.as_uri()}",
        "--headless",
        "--norestore",
        "--nolockcheck",
        "--convert-to",
        target,
        "--outdir",
        str(output),
        str(source),
    ]
    try:
        subprocess.run(  # noqa: S603
            command, capture_output=True, timeout=timeout, env=os.environ | {"HOME": str(work)}
        )
    except subprocess.TimeoutExpired as exc:
        raise ExtractionError("LibreOffice took too long to open this file.") from exc
    result = output / f"{source.stem}.{target}"
    if not result.is_file() or not result.stat().st_size:
        raise ExtractionError(
            "LibreOffice could not open this file. It may be damaged or password-protected."
        )
    return result
