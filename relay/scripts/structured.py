"""Bounded three-way source merges. The parser never executes project code."""
import json
import os
from pathlib import Path
import subprocess

import portable_fs


_SCRIPT = Path(__file__).with_suffix(".cjs")
# The npm CLI runs directly from the archive. Installed skills have a sibling bundle.
if not _SCRIPT.is_file():
    _SCRIPT = _SCRIPT.parents[1] / "bundle" / "scripts" / _SCRIPT.name
_CODE = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts",
         ".json", ".yaml", ".yml", ".css"}
_DOC = {".md", ".markdown"}


def _run(ext, *versions):
    try:
        if any(not isinstance(v, bytes) or len(v) > 1024 * 1024 or b"\0" in v for v in versions):
            raise ValueError("지원하지 않는 파일 크기 또는 형식입니다.")
        payload = json.dumps([ext, *(v.decode() for v in versions)], ensure_ascii=False)
        proc = subprocess.run([portable_fs.executable("node"), "--max-old-space-size=192", str(_SCRIPT)],
                              env={k: os.environ[k] for k in ("PATH", "NODE_PATH", "SYSTEMROOT", "SystemRoot") if k in os.environ},
                              input=payload.encode(), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=6, check=True)
        return proc.stdout
    except (UnicodeError, OSError, subprocess.SubprocessError) as exc:
        raise ValueError("구문 오류, 중복된 키·속성 또는 파일 검사 도구를 확인하세요.") from exc


def candidate(name, base, left, right):
    """Return merged bytes or defer to review on unsupported or ambiguous edits."""
    ext = Path(name).suffix.lower()
    if ext in _CODE | _DOC:
        try:
            return _run(ext, base, left, right)
        except ValueError:
            pass
    return None


def validate(name, result):
    """Check clean text merges too, as duplicate keys can span separate lines."""
    ext = Path(name).suffix.lower()
    if ext in _CODE and result is not None:
        _run(ext, result)
