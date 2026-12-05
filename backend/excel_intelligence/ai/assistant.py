"""AI assistant layer. The model never sees raw rows and never computes numbers:
it writes prose from verified facts, and every number in its prose is checked
against those facts. Anything that fails the check is replaced by the
deterministic text."""
from __future__ import annotations

import json
import re
from typing import Any

from ..engine.insights import allowed_numbers, numbers_in
from ..engine.pipeline import WorkbookAnalysis
from ..engine.qa import OPS, execute_plan, parse_question, validate_plan
from .providers import AISettings, ProviderError, chat, check_url

SYSTEM_NARRATE = (
    "You explain spreadsheet analysis results to a business reader in plain language. "
    "Use ONLY the facts provided. Never invent numbers, never compute new numbers, never claim causation from correlation. "
    "If the facts are insufficient say so. Write 120-200 words. Copy numbers exactly as written in the facts."
)


def facts_for(an: WorkbookAnalysis, limit: int = 40) -> list[str]:
    facts = [an.summary["overview"]]
    facts += [i["text"] for i in an.insights if i["kind"] in ("finding", "trend", "risk", "anomaly", "relationship", "limitation")][:limit]
    return facts


def narrate(an: WorkbookAnalysis, settings: AISettings) -> dict[str, Any]:
    facts = facts_for(an)
    base = " ".join(facts[:6])
    if not settings.enabled:
        return {"mode": "rules", "provider": None, "text": base, "note": "Rule-based summary. Configure Ollama or an API in Settings for a fluent narrative."}
    try:
        check_url(settings.base_url)
        text = chat(settings, SYSTEM_NARRATE, "FACTS:\n- " + "\n- ".join(facts) + "\n\nWrite the executive summary.")
    except ProviderError as e:
        return {"mode": "rules", "provider": settings.provider, "text": base, "note": f"AI service unavailable ({e}). Showing the rule-based summary."}
    allowed = numbers_in(" ".join(facts))
    for c in an.all_calcs():
        allowed |= allowed_numbers([c])
    extra = {n for n in numbers_in(text) if n not in allowed and n not in {"1", "2", "3", "4", "5", "0", "100"}}
    if extra:
        return {"mode": "rules", "provider": settings.provider, "text": base, "note": f"The AI text was rejected because it contained numbers that are not in the analysis ({', '.join(sorted(extra)[:5])}). Showing the verified rule-based summary.", "rejected": text}
    return {"mode": "llm", "provider": f"{settings.provider}:{settings.model}", "text": text.strip(), "note": "Numbers were checked against the analysis."}


def schema_for(an: WorkbookAnalysis) -> dict[str, Any]:
    return {s: {"measures": [c.name for c in sp.columns if c.role == "measure"], "dimensions": [c.name for c in sp.columns if c.role in ("dimension", "identifier")], "time": [c.name for c in sp.columns if c.role == "time"]}
            for s, sp in an.profiles.items()}


def plan_with_llm(an: WorkbookAnalysis, question: str, settings: AISettings) -> dict[str, Any] | None:
    sys_p = ("Convert the question into a JSON plan. Allowed op values: " + ", ".join(OPS) + ". Keys: op, sheet, measure, dimension, n, periods (list of {label,start,end} ISO dates, only for compare_periods). "
             "Use ONLY sheet and column names from the schema. Output JSON only.")
    try:
        raw = chat(settings, sys_p, f"SCHEMA: {json.dumps(schema_for(an))}\nQUESTION: {question}", json_mode=True)
        m = re.search(r"\{.*\}", raw, re.S)
        plan = json.loads(m.group(0)) if m else None
        if not isinstance(plan, dict):
            return None
        plan["question"] = question
        return validate_plan(an, plan)
    except (ProviderError, ValueError, json.JSONDecodeError):
        return None


def ask(an: WorkbookAnalysis, question: str, sheet_hint: str | None, settings: AISettings, sheet_flow) -> dict[str, Any]:
    plan = None
    used_llm = False
    if settings.enabled:
        plan = plan_with_llm(an, question, settings)
        used_llm = plan is not None
    if plan is None:
        plan = parse_question(an, question, sheet_hint)
    res = execute_plan(an, plan, sheet_flow)
    res["source"] = "engine+llm-plan" if used_llm else "engine"
    # optional plain-language rewrite, numbers verified
    if settings.enabled and res["plan"]["op"] in ("explain_change", "explain_chart", "sheet_report", "summary", "correlation"):
        try:
            text = chat(settings, SYSTEM_NARRATE, "FACTS:\n" + res["answer"] + "\n\nExplain this simply for a non-technical reader.")
            extra = {n for n in numbers_in(text) if n not in numbers_in(res["answer"]) and n not in {"1", "2", "3", "0", "100"}}
            if not extra:
                res["answer_plain"] = text.strip()
        except ProviderError:
            pass
    return res
