"""Given: the council's golden set, the same in every step of Module 7. Nothing to write here.

golden.json holds questions that residents, officers and the council's policy team might ask, each judged for the
paragraphs that answer it. The council, its documents and these judgments are invented for the course.
"""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

HERE = Path(__file__).resolve().parent
Audience = Literal["resident", "officer", "policy"]


class Case(BaseModel):
    """One judged question: who asks it, and the paragraphs that answer it, as "<document>#<anchor>"."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    audience: Audience
    question: str
    relevant: tuple[str, ...]


def load_golden(path: Path = HERE / "golden.json") -> list[Case]:
    """The cases of a golden set file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return [Case.model_validate(case) for case in data["cases"]]
