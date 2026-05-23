from __future__ import annotations

from enum import Enum

from pydantic import BaseModel


class ApprovalStatus(str, Enum):
    PENDING  = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ApprovalRecord(BaseModel):
    id: str
    candidate_id: str
    smell_types: list[str]
    rationale: str
    risk_tier: str
    risk_breakdown: dict[str, str]
    unified_diffs: list[str]
    affected_files: list[str]
    steps: list[dict]
    status: ApprovalStatus = ApprovalStatus.PENDING
    rejection_reason: str = ""
    created_at: str
    updated_at: str


class RejectRequest(BaseModel):
    reason: str = ""
