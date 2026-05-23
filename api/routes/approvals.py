from __future__ import annotations

from fastapi import APIRouter, HTTPException

from api.models import ApprovalRecord, ApprovalStatus, RejectRequest
from api.store import list_pending, load_record, update_status

router = APIRouter()


@router.get("/pending", response_model=list[dict])
def get_pending():
    """List all plans awaiting human review."""
    records = list_pending()
    return [
        {
            "id": r.id,
            "candidate_id": r.candidate_id,
            "risk_tier": r.risk_tier,
            "smell_types": r.smell_types,
            "created_at": r.created_at,
        }
        for r in records
    ]


@router.get("/pending/{record_id}", response_model=ApprovalRecord)
def get_record(record_id: str):
    """Return the full approval record including diffs and rationale."""
    record = load_record(record_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Record {record_id!r} not found")
    return record


@router.post("/approve/{record_id}")
def approve_record(record_id: str):
    """Approve a pending plan."""
    if not update_status(record_id, ApprovalStatus.APPROVED):
        raise HTTPException(status_code=404, detail=f"Record {record_id!r} not found")
    return {"id": record_id, "status": "approved"}


@router.post("/reject/{record_id}")
def reject_record(record_id: str, body: RejectRequest):
    """Reject a pending plan with an optional reason."""
    if not update_status(record_id, ApprovalStatus.REJECTED, rejection_reason=body.reason):
        raise HTTPException(status_code=404, detail=f"Record {record_id!r} not found")
    return {"id": record_id, "status": "rejected", "reason": body.reason}
