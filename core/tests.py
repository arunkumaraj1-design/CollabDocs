from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from .models import AuditLog, Comment, Document, DocumentVersion, User, Workspace, WorkspaceMember


class CollabDocsAPITests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create(first_name="Ada", last_name="Owner", email="ada@example.com", phone="+15550000001")
        self.editor = User.objects.create(first_name="Eve", last_name="Editor", email="eve@example.com", phone="+15550000002")
        self.viewer = User.objects.create(first_name="Vic", last_name="Viewer", email="vic@example.com", phone="+15550000003")

    # helpers ---------------------------------------------------------------
    def make_workspace(self):
        res = self.client.post("/api/workspaces/", {"name": "Team", "owner": str(self.owner.id)}, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        return res.data["id"]

    def add_member(self, ws_id, user, role):
        return self.client.post(f"/api/workspaces/{ws_id}/members/", {"user": str(user.id), "role": role}, format="json")

    def make_document(self, ws_id, user=None):
        user = user or self.owner
        return self.client.post(
            "/api/documents/",
            {"title": "Spec", "content": "v1", "workspace": ws_id, "created_by": str(user.id)},
            format="json",
        )

    # users -----------------------------------------------------------------
    def test_user_validation_and_duplicate_conflict(self):
        bad = self.client.post("/api/users/", {"first_name": "A", "last_name": "B", "email": "nope", "phone": "12"}, format="json")
        self.assertEqual(bad.status_code, 400)
        self.assertIn("email", bad.data["details"])
        dup = self.client.post("/api/users/", {"first_name": "A", "last_name": "B", "email": "ADA@example.com", "phone": "+15559999999"}, format="json")
        self.assertEqual(dup.status_code, 409)

    def test_unknown_user_returns_404(self):
        res = self.client.get("/api/users/00000000-0000-0000-0000-000000000000/")
        self.assertEqual(res.status_code, 404)
        self.assertIn("not found", res.data["error"])

    # workspaces ------------------------------------------------------------
    def test_workspace_creation_adds_owner_as_admin(self):
        ws_id = self.make_workspace()
        member = WorkspaceMember.objects.get(workspace_id=ws_id)
        self.assertEqual((member.user, member.role), (self.owner, WorkspaceMember.Role.ADMIN))
        self.assertEqual(self.client.get(f"/api/workspaces/{ws_id}/").data["member_count"], 1)

    @override_settings(DEBUG=True)
    def test_workspace_creation_rolls_back_on_failure(self):
        res = self.client.post("/api/workspaces/?simulate_failure=true", {"name": "Doomed", "owner": str(self.owner.id)}, format="json")
        self.assertEqual(res.status_code, 500)
        self.assertFalse(Workspace.objects.filter(name="Doomed").exists())
        self.assertFalse(WorkspaceMember.objects.exists())
        self.assertFalse(AuditLog.objects.filter(model_name="Workspace").exists())

    def test_duplicate_member_returns_409(self):
        ws_id = self.make_workspace()
        self.assertEqual(self.add_member(ws_id, self.editor, "editor").status_code, 201)
        self.assertEqual(self.add_member(ws_id, self.editor, "viewer").status_code, 409)
        self.assertEqual(self.add_member(ws_id, self.owner, "viewer").status_code, 409)

    # documents -------------------------------------------------------------
    def test_document_versions_and_audit_log(self):
        ws_id = self.make_workspace()
        self.add_member(ws_id, self.editor, "editor")
        res = self.make_document(ws_id)
        self.assertEqual(res.status_code, 201, res.data)
        doc_id = res.data["id"]
        self.assertEqual(res.data["version_count"], 1)

        upd = self.client.put(f"/api/documents/{doc_id}/", {"title": "Spec", "content": "v2", "saved_by": str(self.editor.id)}, format="json")
        self.assertEqual(upd.status_code, 200, upd.data)
        self.assertEqual(upd.data["saved_version"], 2)

        versions = self.client.get(f"/api/documents/{doc_id}/versions/").data["results"]
        self.assertEqual([v["version_number"] for v in versions], [1, 2])
        self.assertEqual([v["content"] for v in versions], ["v1", "v2"])

        logs = AuditLog.objects.filter(model_name="Document", object_id=doc_id).order_by("timestamp")
        self.assertEqual([(l.action, l.actor) for l in logs], [("created", self.owner), ("updated", self.editor)])

        stats = self.client.get(f"/api/documents/{doc_id}/stats/").data
        self.assertEqual((stats["version_count"], stats["contributor_count"]), (2, 2))

    @override_settings(DEBUG=True)
    def test_document_update_rolls_back_on_failure(self):
        ws_id = self.make_workspace()
        doc_id = self.make_document(ws_id).data["id"]
        res = self.client.put(f"/api/documents/{doc_id}/?simulate_failure=true", {"title": "X", "content": "lost", "saved_by": str(self.owner.id)}, format="json")
        self.assertEqual(res.status_code, 500)
        self.assertEqual(Document.objects.get(pk=doc_id).content, "v1")
        self.assertEqual(DocumentVersion.objects.filter(document_id=doc_id).count(), 1)
        self.assertEqual(AuditLog.objects.filter(object_id=doc_id).count(), 1)

    def test_viewer_cannot_create_or_edit_documents(self):
        ws_id = self.make_workspace()
        self.add_member(ws_id, self.viewer, "viewer")
        self.assertEqual(self.make_document(ws_id, self.viewer).status_code, 403)
        doc_id = self.make_document(ws_id).data["id"]
        res = self.client.put(f"/api/documents/{doc_id}/", {"title": "T", "content": "c", "saved_by": str(self.viewer.id)}, format="json")
        self.assertEqual(res.status_code, 403)

    def test_document_list_filters_and_tags(self):
        ws_id = self.make_workspace()
        doc_id = self.make_document(ws_id).data["id"]
        res = self.client.post(f"/api/documents/{doc_id}/tags/", {"names": ["Python", "django"]}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["added"], ["django", "python"])
        self.assertEqual(self.client.get("/api/documents/?tag=python").data["count"], 1)
        self.assertEqual(self.client.get("/api/documents/?search=SPE&status=draft").data["count"], 1)
        self.assertEqual(self.client.get("/api/documents/?status=published").data["count"], 0)
        self.assertEqual(self.client.get("/api/documents/?status=bogus").status_code, 400)

    # comments --------------------------------------------------------------
    def test_threaded_comments(self):
        ws_id = self.make_workspace()
        doc_id = self.make_document(ws_id).data["id"]
        top = self.client.post("/api/comments/", {"document": doc_id, "author": str(self.owner.id), "content": "Hi"}, format="json")
        self.assertEqual(top.status_code, 201, top.data)
        reply = self.client.post("/api/comments/", {"document": doc_id, "author": str(self.owner.id), "content": "Re", "parent": top.data["id"]}, format="json")
        self.assertEqual(reply.status_code, 201)
        tree = self.client.get(f"/api/comments/?document={doc_id}").data
        self.assertEqual(tree["total_comments"], 2)
        self.assertEqual(len(tree["results"]), 1)
        self.assertEqual(tree["results"][0]["replies"][0]["content"], "Re")
        self.assertEqual(self.client.get("/api/comments/").status_code, 400)
        missing = self.client.get("/api/comments/?document=00000000-0000-0000-0000-000000000000")
        self.assertEqual(missing.status_code, 404)

    def test_reply_parent_must_belong_to_same_document(self):
        ws_id = self.make_workspace()
        doc_a = self.make_document(ws_id).data["id"]
        doc_b = self.make_document(ws_id).data["id"]
        parent = Comment.objects.create(document_id=doc_a, author=self.owner, content="A")
        res = self.client.post("/api/comments/", {"document": doc_b, "author": str(self.owner.id), "content": "x", "parent": str(parent.id)}, format="json")
        self.assertEqual(res.status_code, 400)

    # tags & audit logs -----------------------------------------------------
    def test_duplicate_tag_returns_409(self):
        self.assertEqual(self.client.post("/api/tags/", {"name": "python"}, format="json").status_code, 201)
        self.assertEqual(self.client.post("/api/tags/", {"name": " Python "}, format="json").status_code, 409)

    def test_audit_log_filters(self):
        ws_id = self.make_workspace()
        self.make_document(ws_id)
        res = self.client.get(f"/api/audit-logs/?actor={self.owner.id}&date_from=2000-01-01&date_to=2999-12-31")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["count"], 2)  # workspace created + document created
        today = timezone.now().date().isoformat()
        same_day = self.client.get(f"/api/audit-logs/?actor={self.owner.id}&date_from={today}&date_to={today}")
        self.assertEqual(same_day.data["count"], 2)  # date_to covers the whole day
        self.assertEqual(self.client.get("/api/audit-logs/?date_from=2026-02-01&date_to=2026-01-01").status_code, 400)
        self.assertEqual(self.client.get("/api/audit-logs/?date_from=yesterday").status_code, 400)
