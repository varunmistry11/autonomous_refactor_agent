from __future__ import annotations

import datetime
import json
import pathlib

from api.models import ApprovalRecord, ApprovalStatus

_BASE_DIR = pathlib.Path.home() / ".refactor-agent" / "pending"


def _ensure_dir() -> pathlib.Path:
    _BASE_DIR.mkdir(parents=True, exist_ok=True)
    return _BASE_DIR


def save_record(record: ApprovalRecord) -> None:
    d = _ensure_dir()
    (d / f"{record.id}.json").write_text(record.model_dump_json(indent=2), encoding="utf-8")


def load_record(record_id: str) -> ApprovalRecord | None:
    path = _ensure_dir() / f"{record_id}.json"
    if not path.exists():
        return None
    try:
        return ApprovalRecord.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def list_pending() -> list[ApprovalRecord]:
    d = _ensure_dir()
    records: list[ApprovalRecord] = []
    for f in sorted(d.glob("*.json")):
        try:
            r = ApprovalRecord.model_validate_json(f.read_text(encoding="utf-8"))
            if r.status == ApprovalStatus.PENDING:
                records.append(r)
        except Exception:
            pass
    return records


def update_status(
    record_id: str,
    status: ApprovalStatus,
    rejection_reason: str = "",
) -> bool:
    record = load_record(record_id)
    if record is None:
        return False
    record.status = status
    record.rejection_reason = rejection_reason
    record.updated_at = datetime.datetime.utcnow().isoformat()
    save_record(record)
    return True
