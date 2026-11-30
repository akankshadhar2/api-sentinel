"""Versioned prompt templates.

Templates live in ``src/api_sentinel/prompts/<template>/<version>.yaml`` with ``system``
and ``user`` keys, using ``$variable`` placeholders (string.Template, so JSON braces
need no escaping).

**Never edit a published version.** Copy it to a new version (v1 -> v2) instead. Every run
records the template's SHA-256, and ``reproduce`` refuses to run when a template's
content no longer matches.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Any

import yaml

from .provenance import sha256_file

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

# Only these record fields are shown to the model. This allowlist stops gold labels or
# diff-tool verdicts (e.g. oasdiff's ERR/WARN level) from leaking into an LLM-only
# baseline.
PROMPT_FIELDS = ("operation", "location", "change_type", "direction", "before", "after", "message")


class PromptError(ValueError):
    pass


@dataclass(frozen=True)
class PromptTemplate:
    name: str
    version: str
    path: Path
    sha256: str
    system: str
    user: str

    def describe(self) -> dict[str, Any]:
        return {
            "template": self.name,
            "version": self.version,
            "path": f"src/api_sentinel/prompts/{self.path.relative_to(PROMPTS_DIR).as_posix()}",
            "sha256": self.sha256,
            "system": self.system,
            "user": self.user,
        }

    def render(self, record: dict[str, Any], labels: list[str]) -> tuple[str, str]:
        variables = {
            "change_json": json.dumps(
                {k: record[k] for k in PROMPT_FIELDS if k in record}, indent=2, sort_keys=True
            ),
            "labels": ", ".join(labels),
        }
        try:
            return (
                Template(self.system).substitute(variables),
                Template(self.user).substitute(variables),
            )
        except KeyError as exc:
            raise PromptError(f"Prompt {self.name}/{self.version} uses unknown variable {exc}") from None


def render_variables(template: PromptTemplate, variables: dict[str, str]) -> tuple[str, str]:
    """Render a template from explicit variables (used by the change-analysis predictors, which build their own
    allowlisted input view instead of PROMPT_FIELDS)."""
    try:
        return Template(template.system).substitute(variables), Template(template.user).substitute(variables)
    except KeyError as exc:
        raise PromptError(f"Prompt {template.name}/{template.version} uses unknown variable {exc}") from None


def load_prompt(name: str, version: str) -> PromptTemplate:
    path = PROMPTS_DIR / name / f"{version}.yaml"
    if not path.is_file():
        available = sorted(p.relative_to(PROMPTS_DIR).as_posix() for p in PROMPTS_DIR.glob("*/*.yaml"))
        raise PromptError(f"Prompt template not found: {name}/{version}. Available: {available}")
    data = yaml.safe_load(path.read_text()) or {}
    if not isinstance(data.get("system"), str) or not isinstance(data.get("user"), str):
        raise PromptError(f"{path} must define string keys 'system' and 'user'")
    return PromptTemplate(
        name=name, version=version, path=path, sha256=sha256_file(path),
        system=data["system"], user=data["user"],
    )
