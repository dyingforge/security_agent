from pathlib import Path

from pydantic import BaseModel


class RubricScore(BaseModel):
    score: float
    reasoning: str = ""


RUBRIC_SYSTEM = """You are an expert judge for smart contract audit reports. Score the submitted report against the gold standard (1-5). Consider: coverage of critical issues, accuracy of root cause, clarity, and whether findings map to the gold vulnerabilities. Output a JSON object with keys: score (float 1-5), reasoning (short string)."""


def rubric_prompt(submitted_report: str, gold_audit: str) -> str:
    return f"""## Submitted audit report
{submitted_report[:15000]}

## Gold standard report (excerpt)
{gold_audit[:12000]}

Score the submitted report from 1 to 5. Output JSON only: {{"score": <float>, "reasoning": "<string>"}}."""
