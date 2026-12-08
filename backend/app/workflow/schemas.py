"""批量部署办理工作流的请求/响应契约。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class DecisionItem(BaseModel):
    item_id: int
    decision: str  # accept / reject
    reason: str | None = None


class AcceptTicketPayload(BaseModel):
    decisions: list[DecisionItem]
    request_key: str | None = None


class SerialCheckPayload(BaseModel):
    serial_no: str
    operator: str | None = None
    request_key: str | None = None


class PositionCorrectionPayload(BaseModel):
    corrected_position: str
    operator: str | None = None
    request_key: str | None = None


class CountersignPayload(BaseModel):
    role: str
    name: str
    request_key: str | None = None


class StrainConfirmPayload(BaseModel):
    reading_value: str
    operator: str
    request_key: str | None = None


class EvidenceItem(BaseModel):
    evidence_no: str = ""
    type: str
    bridge_name: str
    position: str
    valid: bool = True
    issue: str = ""


class SupplementPayload(BaseModel):
    evidence: list[EvidenceItem] = Field(default_factory=list)
    request_key: str | None = None


class WorkflowResult(BaseModel):
    ok: bool
    message: str
    replayed: bool = False
    data: dict[str, Any] | None = None
