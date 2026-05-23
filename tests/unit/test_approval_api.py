from __future__ import annotations

import datetime
import uuid

import pytest

from api.models import ApprovalRecord, ApprovalStatus


def _make_record(**kwargs) -> ApprovalRecord:
    defaults = dict(
        id=str(uuid.uuid4()),
        candidate_id="com.example.OrderService",
        smell_types=["god_class"],
        rationale="Too many responsibilities",
        risk_tier="YELLOW",
        risk_breakdown={"files": "4 files > 3 threshold"},
        unified_diffs=[],
        affected_files=["OrderService.java"],
        steps=[{"operation": "ExtractMethod", "parameters": {}}],
        created_at=datetime.datetime.utcnow().isoformat(),
        updated_at=datetime.datetime.utcnow().isoformat(),
    )
    defaults.update(kwargs)
    return ApprovalRecord(**defaults)


# ---------------------------------------------------------------------------
# Store tests (use tmp_path to isolate from real ~/.refactor-agent dir)
# ---------------------------------------------------------------------------

class TestApprovalStore:
    def test_save_and_load_round_trip(self, tmp_path, monkeypatch):
        import api.store as store_mod
        monkeypatch.setattr(store_mod, "_BASE_DIR", tmp_path)

        from api.store import load_record, save_record

        record = _make_record()
        save_record(record)

        loaded = load_record(record.id)
        assert loaded is not None
        assert loaded.id == record.id
        assert loaded.candidate_id == record.candidate_id

    def test_load_returns_none_for_missing(self, tmp_path, monkeypatch):
        import api.store as store_mod
        monkeypatch.setattr(store_mod, "_BASE_DIR", tmp_path)

        from api.store import load_record

        assert load_record("nonexistent-id") is None

    def test_list_pending_returns_only_pending(self, tmp_path, monkeypatch):
        import api.store as store_mod
        monkeypatch.setattr(store_mod, "_BASE_DIR", tmp_path)

        from api.store import list_pending, save_record, update_status

        r1 = _make_record()
        r2 = _make_record()
        r3 = _make_record()
        save_record(r1)
        save_record(r2)
        save_record(r3)

        update_status(r2.id, ApprovalStatus.APPROVED)

        pending = list_pending()
        ids = [r.id for r in pending]
        assert r1.id in ids
        assert r3.id in ids
        assert r2.id not in ids

    def test_update_status_persists(self, tmp_path, monkeypatch):
        import api.store as store_mod
        monkeypatch.setattr(store_mod, "_BASE_DIR", tmp_path)

        from api.store import load_record, save_record, update_status

        record = _make_record()
        save_record(record)

        result = update_status(record.id, ApprovalStatus.REJECTED, rejection_reason="Too risky")
        assert result is True

        loaded = load_record(record.id)
        assert loaded.status == ApprovalStatus.REJECTED
        assert loaded.rejection_reason == "Too risky"

    def test_update_status_returns_false_for_missing(self, tmp_path, monkeypatch):
        import api.store as store_mod
        monkeypatch.setattr(store_mod, "_BASE_DIR", tmp_path)

        from api.store import update_status

        assert update_status("no-such-id", ApprovalStatus.APPROVED) is False


# ---------------------------------------------------------------------------
# API endpoint tests (FastAPI TestClient)
# ---------------------------------------------------------------------------

class TestApprovalEndpoints:
    @pytest.fixture
    def client(self, tmp_path, monkeypatch):
        import api.store as store_mod
        monkeypatch.setattr(store_mod, "_BASE_DIR", tmp_path)

        from api.server import create_app
        from fastapi.testclient import TestClient

        return TestClient(create_app())

    def test_get_pending_empty(self, client):
        resp = client.get("/pending")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_get_pending_returns_summary(self, client, tmp_path, monkeypatch):
        import api.store as store_mod
        monkeypatch.setattr(store_mod, "_BASE_DIR", tmp_path)

        from api.store import save_record

        record = _make_record()
        save_record(record)

        resp = client.get("/pending")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["id"] == record.id
        assert data[0]["risk_tier"] == "YELLOW"

    def test_get_pending_by_id(self, client, tmp_path, monkeypatch):
        import api.store as store_mod
        monkeypatch.setattr(store_mod, "_BASE_DIR", tmp_path)

        from api.store import save_record

        record = _make_record()
        save_record(record)

        resp = client.get(f"/pending/{record.id}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["id"] == record.id
        assert data["rationale"] == record.rationale

    def test_get_pending_by_id_404(self, client):
        resp = client.get("/pending/nonexistent")
        assert resp.status_code == 404

    def test_approve_changes_status(self, client, tmp_path, monkeypatch):
        import api.store as store_mod
        monkeypatch.setattr(store_mod, "_BASE_DIR", tmp_path)

        from api.store import load_record, save_record

        record = _make_record()
        save_record(record)

        resp = client.post(f"/approve/{record.id}")
        assert resp.status_code == 200
        assert resp.json()["status"] == "approved"

        updated = load_record(record.id)
        assert updated.status == ApprovalStatus.APPROVED

    def test_approve_404_for_missing(self, client):
        resp = client.post("/approve/no-such-id")
        assert resp.status_code == 404

    def test_reject_stores_reason(self, client, tmp_path, monkeypatch):
        import api.store as store_mod
        monkeypatch.setattr(store_mod, "_BASE_DIR", tmp_path)

        from api.store import load_record, save_record

        record = _make_record()
        save_record(record)

        resp = client.post(f"/reject/{record.id}", json={"reason": "Needs manual review"})
        assert resp.status_code == 200

        updated = load_record(record.id)
        assert updated.status == ApprovalStatus.REJECTED
        assert updated.rejection_reason == "Needs manual review"

    def test_approved_record_not_in_pending_list(self, client, tmp_path, monkeypatch):
        import api.store as store_mod
        monkeypatch.setattr(store_mod, "_BASE_DIR", tmp_path)

        from api.store import save_record

        record = _make_record()
        save_record(record)

        client.post(f"/approve/{record.id}")

        resp = client.get("/pending")
        assert resp.json() == []
