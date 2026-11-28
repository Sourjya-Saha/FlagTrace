"""Read-only repository code-path and git-blame analyzer for suspect & red-herring flags."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

_SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    ".next",
    "__pycache__",
    "expansion",
    "tests",
    "__tests__",
    ".pytest_cache",
    ".ruff_cache",
}
_CODE_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".yaml", ".yml"}


@dataclass
class CodeReference:
    path: str
    line: int
    snippet: str


def find_flag_references(
    repo_root: Path,
    flag_name: str,
    max_matches: int = 4,
    context_lines: int = 18,
) -> list[CodeReference]:
    """Locate runtime source references to `flag_name` and return compact line-numbered snippets."""
    search_root = repo_root / "apps"
    if not search_root.exists():
        search_root = repo_root

    candidates: list[tuple[int, CodeReference]] = []
    if not flag_name:
        return []

    # Prefer application backend code (e.g. checkout-service backend) before UI / scripts
    files: list[Path] = []
    for path in sorted(search_root.rglob("*")):
        if not path.is_file() or path.suffix not in _CODE_SUFFIXES:
            continue
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        if "test_" in path.name or ".test." in path.name:
            continue
        files.append(path)

    files.sort(key=lambda p: (0 if "checkout_backend" in p.parts else 1, len(p.parts), str(p)))

    for path in files:
        try:
            lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue

        for idx, line_text in enumerate(lines, start=1):
            if flag_name in line_text:
                start = max(1, idx - 2)
                end = min(len(lines), idx + context_lines)
                numbered: list[str] = []
                for ln in range(start, end + 1):
                    text_ln = lines[ln - 1]
                    if ln > idx + 1 and text_ln.lstrip().startswith("@app."):
                        break
                    numbered.append(f"{ln}: {text_ln}")
                rel = str(path.relative_to(repo_root)) if path.is_relative_to(repo_root) else str(path)
                snippet = "\n".join(numbered)
                # Rank actual flag evaluation calls in checkout/payment execution highest
                priority = 3
                if "checkout_backend" in path.parts:
                    priority = 2
                if any(tok in line_text for tok in ("get_feature_value", "is_feature_enabled")):
                    priority = 1
                    if "checkout" in snippet and (
                        "calculate_total" in snippet or "is_guest" in snippet
                    ):
                        priority = 0
                candidates.append((priority, CodeReference(path=rel, line=idx, snippet=snippet)))

    candidates.sort(key=lambda item: (item[0], item[1].path, item[1].line))
    return [ref for _, ref in candidates[:max_matches]]


def recent_git_commits(repo_root: Path, limit: int = 5) -> list[str]:
    """Return recent commit one-liners without failing outside git checkouts."""
    if not (repo_root / ".git").exists():
        return []
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "log", f"-n{limit}", "--oneline"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0:
            return []
        return [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError):
        return []
