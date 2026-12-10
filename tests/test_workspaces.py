from audit.models import AuditLog
from workspaces.models import Workspace, WorkspaceMember

from .base import BaseAPITestCase


class WorkspaceCrudTests(BaseAPITestCase):
    def url(self, suffix=""):
        return f"/api/workspaces/{self.workspace.pk}/{suffix}"

    def test_create_adds_owner_as_admin_and_audits(self):
        self.login(self.outsider)
        response = self.client.post("/api/workspaces/", {"name": "Marketing"})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["my_role"], "admin")
        self.assertEqual(response.data["member_count"], 1)
        self.assertTrue(response.data["is_active"])
        membership = WorkspaceMember.objects.get(workspace_id=response.data["id"])
        self.assertEqual((membership.user, membership.role), (self.outsider, "admin"))
        self.assertTrue(AuditLog.objects.filter(object_id=response.data["id"], action="created").exists())

    def test_short_name_rejected(self):
        self.login(self.admin)
        response = self.client.post("/api/workspaces/", {"name": " a "})
        self.assertEqual(response.status_code, 400)
        self.assertIn("name", response.data)

    def test_list_only_shows_my_workspaces_with_counts(self):
        self.make_document()
        self.make_document()
        self.login(self.viewer)
        response = self.client.get("/api/workspaces/")
        self.assertEqual(response.data["count"], 1)
        item = response.data["results"][0]
        self.assertEqual((item["member_count"], item["document_count"], item["my_role"]), (3, 2, "viewer"))
        self.login(self.outsider)
        self.assertEqual(self.client.get("/api/workspaces/").data["count"], 0)

    def test_search_and_date_filters(self):
        self.login(self.admin)
        self.assertEqual(self.client.get("/api/workspaces/?search=engine").data["count"], 1)
        self.assertEqual(self.client.get("/api/workspaces/?search=zzz").data["count"], 0)
        self.assertEqual(self.client.get("/api/workspaces/?created_after=2999-01-01").data["count"], 0)
        self.assertEqual(self.client.get("/api/workspaces/?created_before=2999-01-01").data["count"], 1)
        self.assertEqual(self.client.get("/api/workspaces/?created_after=nonsense").status_code, 400)
        self.assertEqual(self.client.get("/api/workspaces/?created_after=2026-13-45").status_code, 400)

    def test_outsider_gets_404(self):
        self.login(self.outsider)
        for response in (
            self.client.get(self.url()),
            self.client.patch(self.url(), {"name": "Stolen"}),
            self.client.delete(self.url()),
            self.client.get(self.url("members/")),
            self.client.get(self.url("stats/")),
        ):
            self.assertEqual(response.status_code, 404)

    def test_only_admin_can_update(self):
        for user in (self.editor, self.viewer):
            self.login(user)
            self.assertEqual(self.client.patch(self.url(), {"name": "Renamed"}).status_code, 403)
            self.assertEqual(self.client.delete(self.url()).status_code, 403)
        self.login(self.admin)
        response = self.client.put(self.url(), {"name": "Renamed", "description": "New"})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["name"], "Renamed")

    def test_delete_is_soft_and_hides_everything(self):
        document = self.make_document()
        self.login(self.admin)
        self.assertEqual(self.client.delete(self.url()).status_code, 204)
        self.assertFalse(Workspace.objects.get(pk=self.workspace.pk).is_active)
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.assertEqual(self.client.get(f"/api/documents/{document.pk}/").status_code, 404)


class MembershipTests(BaseAPITestCase):
    def members_url(self, user=None):
        base = f"/api/workspaces/{self.workspace.pk}/members/"
        return base if user is None else f"{base}{user.pk}/"

    def test_admin_adds_member(self):
        self.login(self.admin)
        response = self.client.post(self.members_url(), {"user_id": self.outsider.pk, "role": "editor"})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["user"]["username"], "outsider_user")

    def test_duplicate_member_is_409_and_leaves_no_audit_entry(self):
        before = AuditLog.objects.filter(action="member_added").count()
        self.login(self.admin)
        response = self.client.post(self.members_url(), {"user_id": self.editor.pk, "role": "viewer"})
        self.assertEqual(response.status_code, 409)
        self.assertIn("already a member", response.data["detail"])
        self.assertEqual(AuditLog.objects.filter(action="member_added").count(), before)
        self.assertEqual(
            WorkspaceMember.objects.get(workspace=self.workspace, user=self.editor).role, "editor"
        )

    def test_invalid_payloads(self):
        self.login(self.admin)
        for payload in (
            {},
            {"user_id": self.outsider.pk, "role": "superuser"},
            {"user_id": "00000000-0000-0000-0000-000000000000", "role": "viewer"},
            {"user_id": "not-a-uuid", "role": "viewer"},
        ):
            self.assertEqual(self.client.post(self.members_url(), payload).status_code, 400, payload)

    def test_non_admins_cannot_manage_members(self):
        for user in (self.editor, self.viewer):
            self.login(user)
            add = self.client.post(self.members_url(), {"user_id": self.outsider.pk, "role": "admin"})
            self.assertEqual(add.status_code, 403)
            promote = self.client.patch(self.members_url(user), {"role": "admin"})
            self.assertEqual(promote.status_code, 403)
            self.assertEqual(self.client.delete(self.members_url(self.admin)).status_code, 403)

    def test_list_members_with_role_filter(self):
        self.login(self.viewer)
        self.assertEqual(self.client.get(self.members_url()).data["count"], 3)
        filtered = self.client.get(self.members_url() + "?role=admin,editor")
        self.assertEqual(filtered.data["count"], 2)
        self.assertEqual(self.client.get(self.members_url() + "?role=king").status_code, 400)

    def test_change_role(self):
        self.login(self.admin)
        response = self.client.put(self.members_url(self.viewer), {"role": "editor"})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["role"], "editor")

    def test_remove_member_revokes_access(self):
        self.login(self.admin)
        self.assertEqual(self.client.delete(self.members_url(self.viewer)).status_code, 204)
        self.assertEqual(self.client.delete(self.members_url(self.viewer)).status_code, 404)
        self.login(self.viewer)
        self.assertEqual(self.client.get(f"/api/workspaces/{self.workspace.pk}/").status_code, 404)

    def test_owner_is_protected(self):
        self.login(self.admin)
        self.assertEqual(self.client.delete(self.members_url(self.admin)).status_code, 409)
        demote = self.client.patch(self.members_url(self.admin), {"role": "viewer"})
        self.assertEqual(demote.status_code, 409)


class StatsTests(BaseAPITestCase):
    def test_stats_aggregates_real_data(self):
        self.make_document()
        self.make_document(status="published")
        self.login(self.viewer)
        response = self.client.get(f"/api/workspaces/{self.workspace.pk}/stats/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["documents"], {"total": 2, "draft": 1, "published": 1, "archived": 0}
        )
        self.assertEqual(response.data["members"]["by_role"], {"admin": 1, "editor": 1, "viewer": 1})
        self.assertEqual(response.data["top_authors"], [{"username": "editor_user", "documents": 2}])
