"""批量部署办理工作流 HTTP 接口。

路由全部挂在 /api/workflow 下，与通用资源路由 /api/{module} 互不干扰；
路由层只做参数装配，业务判断全部在 DeployWorkflowService 内。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.workflow.schemas import (
    AcceptTicketPayload,
    CountersignPayload,
    PositionCorrectionPayload,
    SerialCheckPayload,
    StrainConfirmPayload,
    SupplementPayload,
)
from app.workflow.service import DeployWorkflowService
from app.workflow.seed import ENGINEER, REGISTRAR, REVIEWER

router = APIRouter(prefix="/api/workflow", tags=["批量部署办理"])

service = DeployWorkflowService()


@router.get("/tickets")
def list_tickets():
    return {"items": service.list_tickets()}


@router.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: int):
    ticket = service.get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail=f"办理单 {ticket_id} 不存在或已归档")
    return ticket


@router.post("/tickets/{ticket_id}/accept")
def accept_ticket(ticket_id: int, payload: AcceptTicketPayload):
    decisions = [item.model_dump() for item in payload.decisions]
    result = service.accept_ticket(ticket_id, decisions, request_key=payload.request_key)
    return result


@router.get("/pending")
def list_pending(bridge_name: str | None = None):
    return {"items": service.list_pending(bridge_name)}


@router.get("/pending/{pending_id}")
def get_pending(pending_id: int):
    pending = service.get_pending(pending_id)
    if pending is None:
        raise HTTPException(status_code=404, detail=f"待校验项 {pending_id} 不存在或已归档")
    return pending


@router.post("/pending/{pending_id}/countersign")
def countersign(pending_id: int, payload: CountersignPayload):
    return service.countersign(
        pending_id, role=payload.role, name=payload.name,
        request_key=payload.request_key,
    )


@router.post("/pending/{pending_id}/strain-confirm")
def strain_confirm(pending_id: int, payload: StrainConfirmPayload):
    return service.confirm_strain(
        pending_id, payload.reading_value,
        operator=payload.operator, request_key=payload.request_key,
    )


@router.get("/receipts/{receipt_id}/reopen")
def reopen_receipt(receipt_id: int):
    result = service.reopen_receipt(receipt_id)
    if not result["ok"]:
        raise HTTPException(status_code=404, detail=result["message"])
    return result


@router.post("/events/{event_id}/serial-check")
def submit_serial_check(event_id: int, payload: SerialCheckPayload):
    return service.submit_serial_check(
        event_id, payload.serial_no,
        operator=payload.operator or ENGINEER,
        request_key=payload.request_key,
    )


@router.post("/events/{event_id}/correct-position")
def correct_position(event_id: int, payload: PositionCorrectionPayload):
    return service.confirm_position_correction(
        event_id, payload.corrected_position,
        operator=payload.operator or REGISTRAR,
        request_key=payload.request_key,
    )


@router.post("/items/{item_id}/supplement")
def supplement(item_id: int, payload: SupplementPayload):
    evidence = [item.model_dump() for item in payload.evidence]
    return service.submit_supplement(item_id, evidence, request_key=payload.request_key)


@router.get("/results")
def list_results():
    return {"items": service.list_results()}


@router.get("/devices/{device_no}/trace")
def trace_device(device_no: str):
    return service.trace_device(device_no)


@router.get("/constants")
def workflow_constants():
    """前端角色下拉和提示文案统一从后端取，避免两边各写一份。"""
    return {
        "engineer": ENGINEER,
        "reviewer": REVIEWER,
        "registrar": REGISTRAR,
        "valid_evidence_types": ["安装回执", "安装确认单", "现场校核记录"],
    }
