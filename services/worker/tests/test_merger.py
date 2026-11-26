"""Unit tests for finding fingerprinting and cross-agent merging.

Run from the repo root:  python -m pytest services/worker/tests
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.merger import merge_findings

from shared.domain.enums import AgentType, Severity
from shared.domain.models import AgentResult, CodeLocation, ReviewFinding


def _finding(
    agent: AgentType, severity: Severity, title: str, line: int = 10, conf: float = 0.8
):
    return ReviewFinding(
        agent_type=agent,
        severity=severity,
        location=CodeLocation(file_path="app/db.py", line_start=line),
        title=title,
        description="User input is concatenated into a SQL query string.",
        confidence=conf,
    )


def _result(agent: AgentType, *findings: ReviewFinding) -> AgentResult:
    return AgentResult(
        agent_type=agent, findings=list(findings), summary="ok", model_used="test"
    )


def test_same_issue_from_two_agents_is_merged() -> None:
    sec = _finding(
        AgentType.SECURITY, Severity.CRITICAL, "SQL injection in query", conf=0.9
    )
    static = _finding(
        AgentType.STATIC_ANALYSIS, Severity.HIGH, "SQL Injection in query!", conf=0.7
    )

    merged = merge_findings(
        [
            _result(AgentType.SECURITY, sec),
            _result(AgentType.STATIC_ANALYSIS, static),
        ]
    )

    assert len(merged) == 1
    assert merged[0].agent_type == AgentType.SECURITY  # most severe wins
    assert merged[0].severity == Severity.CRITICAL
    assert "also:static_analysis" in merged[0].tags
    assert merged[0].confidence > 0.9  # cross-agent boost


def test_different_lines_are_not_merged() -> None:
    a = _finding(AgentType.SECURITY, Severity.HIGH, "SQL injection", line=10)
    b = _finding(AgentType.STYLE, Severity.LOW, "SQL injection", line=42)

    merged = merge_findings(
        [_result(AgentType.SECURITY, a), _result(AgentType.STYLE, b)]
    )

    assert len(merged) == 2
    assert [f.severity for f in merged] == [
        Severity.HIGH,
        Severity.LOW,
    ]  # sorted by severity


def test_merged_findings_are_json_serialisable() -> None:
    import json

    f = _finding(AgentType.SECURITY, Severity.HIGH, "x")
    json.dumps(f.model_dump(mode="json"))  # must not raise (UUID → str)
