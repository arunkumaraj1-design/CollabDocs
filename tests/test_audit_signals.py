from django.db.models.signals import post_save

from audit.models import AuditLog
from documents.models import Document
from documents.services import update_document

from .base import BaseAPITestCase


class DocumentSignalTests(BaseAPITestCase):
    def entries(self, document):
        return list(
            AuditLog.objects.filter(model_name="Document", object_id=document.pk).order_by("timestamp")
        )

    def test_create_writes_exactly_one_created_entry(self):
        document = self.make_document()
        (entry,) = self.entries(document)
        self.assertEqual(
            (entry.actor, entry.action, entry.model_name, entry.object_id),
            (self.editor, "created", "Document", document.pk),
        )
        self.assertEqual(entry.workspace, self.workspace)

    def test_update_writes_updated_entry_with_the_updating_actor(self):
        document = self.make_document()
        update_document(document.pk, self.admin, {"title": "Changed"})
        created, updated = self.entries(document)
        self.assertEqual((updated.action, updated.actor), ("updated", self.admin))

    def test_plain_orm_save_is_audited_too(self):
        document = Document.objects.create(workspace=self.workspace, title="x", created_by=self.admin)
        document.save()
        self.assertEqual([e.action for e in self.entries(document)], ["created", "updated"])

    def test_signal_is_registered_once(self):
        uids = [key[0] for key, *_ in post_save.receivers]
        self.assertEqual(uids.count("documents.audit_save"), 1)


class AuditLogApiTests(BaseAPITestCase):
    def test_admin_sees_workspace_history(self):
        document = self.make_document()
        self.login(self.admin)
        response = self.client.get(f"/api/audit-logs/?object_id={document.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        entry_id = response.data["results"][0]["id"]
        self.assertEqual(self.client.get(f"/api/audit-logs/{entry_id}/").status_code, 200)

    def test_non_admin_sees_only_own_actions(self):
        self.make_document()  # by editor
        self.login(self.viewer)
        self.assertEqual(self.client.get("/api/audit-logs/").data["count"], 0)
        self.login(self.editor)
        results = self.client.get("/api/audit-logs/").data["results"]
        self.assertEqual({r["actor"]["username"] for r in results}, {"editor_user"})

    def test_outsider_cannot_read_an_entry(self):
        self.make_document()
        entry = AuditLog.objects.first()
        self.login(self.outsider)
        self.assertEqual(self.client.get(f"/api/audit-logs/{entry.pk}/").status_code, 404)

    def test_filters(self):
        self.make_document()
        self.login(self.admin)
        get = lambda q: self.client.get(f"/api/audit-logs/?{q}")  # noqa: E731
        self.assertEqual(get("action=member_added").data["count"], 2)
        self.assertEqual(get("action=created,member_added").data["count"], 4)
        self.assertEqual(get("model_name=document").data["count"], 1)
        self.assertEqual(get(f"actor={self.editor.pk}").data["count"], 1)
        self.assertEqual(get("since=2999-01-01").data["count"], 0)
        self.assertEqual(get("action=hacked").status_code, 400)
        self.assertEqual(get("object_id=abc").status_code, 400)

    def test_summary_groups_by_action(self):
        self.login(self.admin)
        data = self.client.get("/api/audit-logs/summary/").data
        self.assertEqual(data, {"total": 3, "by_action": {"created": 1, "member_added": 2}})

    def test_audit_log_is_read_only(self):
        self.login(self.admin)
        entry = AuditLog.objects.first()
        self.assertEqual(self.client.post("/api/audit-logs/", {}).status_code, 405)
        self.assertEqual(self.client.delete(f"/api/audit-logs/{entry.pk}/").status_code, 405)
