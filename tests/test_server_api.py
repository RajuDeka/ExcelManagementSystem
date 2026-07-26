"""FastAPI tests for the LAN-only Excel server component."""

from io import BytesIO
import tempfile
import unittest
from pathlib import Path

import pandas as pd
from PIL import Image

from models.user import UserRole
from server.app import create_app
from server.config import ServerConfig
from services.auth_service import AuthService
from services.excel_service import ExcelService


class ServerApiTests(unittest.TestCase):
    """Verify authentication, authorization, records, images, exports, and atomic persistence APIs."""

    def setUp(self) -> None:
        """Create an isolated server workbook and FastAPI test client."""
        from fastapi.testclient import TestClient

        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        workbook = self.root / "records.xlsx"
        ExcelService().save_as(pd.DataFrame([{"Employee ID": "EMP-001", "Name": "Ada", "Department": "Operations"}]), workbook)
        config = ServerConfig(data_root=self.root / "server_data", workbook_path=workbook,
                              token_secret="unit-test-secret", token_ttl_minutes=60)
        auth = AuthService(config.data_root / "users.json")
        auth.add_user("admin", "Admin@123", UserRole.ADMIN)
        self.client = TestClient(create_app(config))

    def tearDown(self) -> None:
        """Close the isolated temporary server installation."""
        self.client.close()
        self._temporary_directory.cleanup()

    def _token(self, username: str = "admin", password: str = "Admin@123") -> dict:
        """Return an Authorization header for a valid server account."""
        response = self.client.post("/auth/login", json={"username": username, "password": password})
        self.assertEqual(response.status_code, 200)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def test_health_auth_roles_records_export_and_atomic_save(self) -> None:
        """Exercise core LAN API behavior while retaining one authoritative Excel workbook."""
        self.assertEqual(self.client.get("/health").json()["status"], "ok")
        self.assertEqual(self.client.get("/records").status_code, 401)
        admin = self._token()
        records_response = self.client.get("/records", headers=admin)
        self.assertEqual(records_response.status_code, 200)
        record = records_response.json()["records"][0]
        version = records_response.json()["data_version"]
        self.assertEqual(record["record_version"], 1)
        self.assertEqual(record["last_modified_by"], "System Migration")

        updated = record["values"]
        updated["Name"] = "Ada Updated"
        response = self.client.put(f"/records/{record['record_id']}", headers=admin,
                                   json={"values": updated, "expected_version": version, "record_version": record["record_version"]})
        self.assertEqual(response.status_code, 200)
        self.assertGreater(response.json()["data_version"], version)
        self.assertEqual(self.client.post("/records/search", headers=admin, json={"query": "updated"}).json()["records"][0]["values"]["Name"], "Ada Updated")

        self.assertEqual(self.client.post("/auth/users", headers=admin,
                                          json={"username": "viewer", "password": "ViewerPass1", "role": "Viewer"}).status_code, 200)
        viewer = self._token("viewer", "ViewerPass1")
        self.assertEqual(self.client.put(f"/records/{record['record_id']}", headers=viewer,
                                         json={"values": updated, "record_version": record["record_version"]}).status_code, 403)

        exported = self.client.post("/exports", headers=viewer, json={"filename": "operations.xlsx", "query": "operations"})
        self.assertEqual(exported.status_code, 200)
        self.assertEqual(exported.headers["content-type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.assertTrue(list((self.root / "backups").glob("records_*.xlsx")))

    def test_logout_revokes_active_token(self) -> None:
        """Invalidate a logged-out session so its bearer token cannot make later server requests."""
        admin = self._token()
        self.assertEqual(self.client.post("/auth/logout", headers=admin).status_code, 200)
        self.assertEqual(self.client.get("/records", headers=admin).status_code, 401)

    def test_photo_upload_and_path_traversal_protection(self) -> None:
        """Upload a valid image through the server and reject unsafe export destinations."""
        admin = self._token()
        record = self.client.get("/records", headers=admin).json()["records"][0]
        image = BytesIO()
        Image.new("RGB", (20, 20), "green").save(image, "PNG")
        image.seek(0)
        audited_headers = {**admin, "X-Client-Computer": "CLIENT-PC-01"}
        uploaded = self.client.post(f"/records/{record['record_id']}/photo", headers=audited_headers,
                                    params={"record_version": record["record_version"]},
                                    files={"file": ("profile.png", image.getvalue(), "image/png")})
        self.assertEqual(uploaded.status_code, 200)
        self.assertEqual(self.client.get(f"/records/{record['record_id']}/photo", headers=admin).status_code, 200)
        audit = self.client.get("/audit", headers=admin)
        self.assertEqual(audit.status_code, 200)
        photo_event = next(entry for entry in audit.json()["entries"] if entry["action"] == "photo_uploaded")
        self.assertEqual(photo_event["record_id"], record["record_id"])
        self.assertEqual(photo_event["client_computer"], "CLIENT-PC-01")
        self.assertNotIn(image.getvalue().decode("latin1"), str(photo_event))
        self.assertEqual(self.client.post("/exports", headers=admin, json={"filename": "../unsafe.xlsx"}).status_code, 422)

    def test_invalid_and_oversized_photo_uploads_are_rejected(self) -> None:
        """Reject unsupported image contents and bounded multipart uploads before central storage changes."""
        admin = self._token()
        record = self.client.get("/records", headers=admin).json()["records"][0]
        invalid = self.client.post(f"/records/{record['record_id']}/photo", headers=admin,
                                   params={"record_version": record["record_version"]},
                                   files={"file": ("invalid.jpg", b"not-an-image", "image/jpeg")})
        self.assertEqual(invalid.status_code, 400)
        image = BytesIO()
        Image.new("RGB", (10, 10), "blue").save(image, "PNG")
        oversized = self.client.post(f"/records/{record['record_id']}/photo", headers=admin,
                                     params={"record_version": record["record_version"]},
                                     files={"file": ("large.png", image.getvalue() + (b"x" * (6 * 1024 * 1024)), "image/png")})
        self.assertEqual(oversized.status_code, 400)

    def test_audit_records_field_changes_and_admin_only_access(self) -> None:
        """Keep a central, filtered, non-secret audit trail for successful business updates."""
        admin = self._token()
        record = self.client.get("/records", headers=admin).json()["records"][0]
        values = dict(record["values"])
        values["Name"] = "Ada Audited"
        response = self.client.put(f"/records/{record['record_id']}", headers={**admin, "X-Client-Computer": "DESKTOP-7"},
                                   json={"values": values, "record_version": record["record_version"]})
        self.assertEqual(response.status_code, 200)
        audit = self.client.get(f"/audit?record_id={record['record_id']}", headers=admin)
        self.assertEqual(audit.status_code, 200)
        event = next(item for item in audit.json()["entries"] if item["action"] == "record_updated")
        self.assertEqual(event["username"], "admin")
        self.assertEqual(event["client_computer"], "DESKTOP-7")
        self.assertIn("Name", event["changed_fields"])
        self.assertEqual(event["old_value"]["Name"], "Ada")
        self.assertEqual(event["new_value"]["Name"], "Ada Audited")
        self.assertTrue(event["success"])

        self.client.post("/auth/users", headers=admin,
                         json={"username": "viewer", "password": "ViewerPass1", "role": "Viewer"})
        self.assertEqual(self.client.get("/audit", headers=self._token("viewer", "ViewerPass1")).status_code, 403)

    def test_audit_records_custom_field_definition_change(self) -> None:
        """Capture admin custom-field definition changes with their stable FieldId as the affected ID."""
        admin = self._token()
        version = self.client.get("/data-version", headers=admin).json()["data_version"]
        created = self.client.post("/field-definitions", headers=admin, json={
            "expected_version": version,
            "values": {"FieldName": "Clearance", "DisplayLabel": "Security Clearance",
                       "DataType": "Choice list", "Section": "Service", "DisplayOrder": 1,
                       "Choices": "Low | High"},
        })
        self.assertEqual(created.status_code, 200)
        field_id = created.json()["field_definition"]["field_id"]
        events = self.client.get(f"/audit?record_id={field_id}", headers=admin).json()["entries"]
        event = next(item for item in events if item["action"] == "field_definition_created")
        self.assertEqual(event["new_value"]["display_label"], "Security Clearance")
        self.assertTrue(event["success"])

    def test_stale_record_update_returns_latest_record_without_last_write_wins(self) -> None:
        """Reject a second user's stale edit with HTTP 409 and reloadable latest record data."""
        admin = self._token()
        self.client.post("/auth/users", headers=admin,
                         json={"username": "editor", "password": "EditorPass1", "role": "Editor"})
        editor = self._token("editor", "EditorPass1")
        original = self.client.get("/records", headers=admin).json()["records"][0]

        first_values = dict(original["values"])
        first_values["Remarks"] = "Saved by admin"
        first = self.client.put(f"/records/{original['record_id']}", headers=admin,
                                json={"values": first_values, "record_version": original["record_version"]})
        self.assertEqual(first.status_code, 200)

        stale_values = dict(original["values"])
        stale_values["Feedback"] = "Stale editor edit"
        conflict = self.client.put(f"/records/{original['record_id']}", headers=editor,
                                   json={"values": stale_values, "record_version": original["record_version"]})
        self.assertEqual(conflict.status_code, 409)
        payload = conflict.json()["error"]
        self.assertEqual(payload["code"], "record_conflict")
        self.assertEqual(payload["latest_record"]["values"]["Remarks"], "Saved by admin")
        self.assertEqual(payload["latest_record"]["record_version"], original["record_version"] + 1)
        latest = self.client.get(f"/records/{original['record_id']}", headers=editor).json()["record"]
        self.assertNotEqual(latest["values"]["Feedback"], "Stale editor edit")
