from audit.models import AuditLog
from documents.models import Document, DocumentVersion, Tag
from workspaces.services import create_workspace

from .base import BaseAPITestCase


class DocumentCrudTests(BaseAPITestCase):
    def create(self, **extra):
        payload = {"workspace": str(self.workspace.pk), "title": "Spec", "content": "Hello", **extra}
        return self.client.post("/api/documents/", payload)

    def versions_of(self, document_id):
        return list(
            DocumentVersion.objects.filter(document_id=document_id)
            .order_by("version_number")
            .values_list("version_number", "title")
        )

    def test_editor_creates_document_with_version_one(self):
        self.login(self.editor)
        response = self.create()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["version_count"], 1)
        self.assertEqual(response.data["status"], "draft")
        self.assertTrue(response.data["can_edit"])
        self.assertEqual(self.versions_of(response.data["id"]), [(1, "Spec")])

    def test_each_update_adds_a_sequential_version(self):
        self.login(self.editor)
        document_id = self.create().data["id"]
        url = f"/api/documents/{document_id}/"
        self.assertEqual(self.client.patch(url, {"title": "Spec 2"}).data["version_count"], 2)
        put = self.client.put(url, {"title": "Spec 3", "content": "Bye"})
        self.assertEqual(put.status_code, 200, put.data)
        self.assertEqual(put.data["version_count"], 3)
        self.assertEqual(self.versions_of(document_id), [(1, "Spec"), (2, "Spec 2"), (3, "Spec 3")])

    def test_numbering_is_per_document(self):
        first, second = self.make_document(), self.make_document()
        self.assertEqual(first.versions.get().version_number, 1)
        self.assertEqual(second.versions.get().version_number, 1)

    def test_viewer_can_read_but_not_write(self):
        document = self.make_document()
        tag = Tag.objects.create(name="python", created_by=self.admin)
        url = f"/api/documents/{document.pk}/"
        self.login(self.viewer)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertFalse(self.client.get(url).data["can_edit"])
        self.assertEqual(self.create().status_code, 403)
        self.assertEqual(self.client.patch(url, {"title": "x"}).status_code, 403)
        self.assertEqual(self.client.put(url, {"title": "x"}).status_code, 403)
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.assertEqual(self.client.post(url + "restore/", {"version_number": 1}).status_code, 403)
        self.assertEqual(self.client.post(url + "tags/", {"tag_id": tag.pk}).status_code, 403)
        self.assertEqual(self.client.delete(f"{url}tags/{tag.pk}/").status_code, 403)

    def test_outsider_cannot_see_or_touch(self):
        document = self.make_document()
        url = f"/api/documents/{document.pk}/"
        self.login(self.outsider)
        self.assertEqual(self.client.get("/api/documents/").data["count"], 0)
        for response in (
            self.client.get(url),
            self.client.patch(url, {"title": "x"}),
            self.client.delete(url),
            self.client.get(url + "versions/"),
            self.client.get(url + "summary/"),
            self.client.post(url + "restore/", {"version_number": 1}),
        ):
            self.assertEqual(response.status_code, 404)
        # Creating inside someone else's workspace is rejected too.
        self.assertEqual(self.create().status_code, 400)
        self.assertEqual(Document.objects.count(), 1)

    def test_cannot_move_document_to_another_workspace(self):
        document = self.make_document()
        other = create_workspace(self.editor, name="Private")
        self.login(self.editor)
        response = self.client.patch(f"/api/documents/{document.pk}/", {"workspace": str(other.pk)})
        self.assertEqual(response.status_code, 400)

    def test_only_admin_changes_status(self):
        self.login(self.editor)
        self.assertEqual(self.create(status="published").status_code, 403)
        document = self.make_document()
        url = f"/api/documents/{document.pk}/"
        self.assertEqual(self.client.patch(url, {"status": "published"}).status_code, 403)
        self.login(self.admin)
        self.assertEqual(self.client.patch(url, {"status": "published"}).status_code, 200)
        self.assertEqual(self.client.patch(url, {"status": "archived"}).status_code, 200)

    def test_invalid_status_transition(self):
        document = self.make_document(status="archived")
        self.login(self.admin)
        response = self.client.patch(f"/api/documents/{document.pk}/", {"status": "published"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("status", response.data)

    def test_invalid_payloads(self):
        self.login(self.editor)
        self.assertEqual(self.client.post("/api/documents/", {}).status_code, 400)
        self.assertEqual(self.create(title="   ").status_code, 400)
        self.assertEqual(self.create(status="bogus").status_code, 400)

    def test_only_admin_deletes_and_deletion_is_audited(self):
        document = self.make_document()
        url = f"/api/documents/{document.pk}/"
        self.login(self.editor)
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.login(self.admin)
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertTrue(AuditLog.objects.filter(object_id=document.pk, action="deleted").exists())


class VersionHistoryTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.document = self.make_document(title="One", content="alpha")
        self.url = f"/api/documents/{self.document.pk}/"
        self.login(self.editor)
        self.client.patch(self.url, {"title": "Two", "content": "beta"})

    def test_history_newest_first(self):
        response = self.client.get(self.url + "versions/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([v["version_number"] for v in response.data["results"]], [2, 1])

    def test_restore_creates_a_new_version(self):
        response = self.client.post(self.url + "restore/", {"version_number": 1})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual((response.data["title"], response.data["content"]), ("One", "alpha"))
        self.assertEqual(response.data["version_count"], 3)
        entry = AuditLog.objects.filter(object_id=self.document.pk).order_by("-timestamp").first()
        self.assertEqual((entry.action, entry.details["restored_from_version"]), ("updated", 1))

    def test_restore_errors(self):
        self.assertEqual(self.client.post(self.url + "restore/", {"version_number": 99}).status_code, 404)
        self.assertEqual(self.client.post(self.url + "restore/", {"version_number": 0}).status_code, 400)
        self.assertEqual(self.client.post(self.url + "restore/", {}).status_code, 400)


class DocumentFilterTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.by_title = self.make_document(title="Django guide", content="web")
        self.by_content = self.make_document(title="Notes", content="all about django")
        self.other = self.make_document(title="Recipes", content="soup", status="published")
        self.by_title.tags.add(Tag.objects.create(name="python"))
        self.login(self.viewer)

    def ids(self, query):
        response = self.client.get(f"/api/documents/?{query}")
        self.assertEqual(response.status_code, 200, response.data)
        return {item["id"] for item in response.data["results"]}

    def expected(self, *documents):
        return {str(d.pk) for d in documents}

    def test_search_matches_title_or_content(self):
        self.assertEqual(self.ids("search=django"), self.expected(self.by_title, self.by_content))

    def test_status_in_filter(self):
        self.assertEqual(self.ids("status=published"), self.expected(self.other))
        self.assertEqual(len(self.ids("status=draft,published")), 3)

    def test_tag_workspace_and_date_filters(self):
        self.assertEqual(self.ids("tag=Python"), self.expected(self.by_title))
        self.assertEqual(len(self.ids(f"workspace={self.workspace.pk}")), 3)
        self.assertEqual(self.ids("created_after=2999-01-01"), set())
        today = self.other.created_at.date().isoformat()
        self.assertEqual(len(self.ids(f"created_after={today}&created_before={today}")), 3)

    def test_ordering(self):
        response = self.client.get("/api/documents/?ordering=title")
        titles = [item["title"] for item in response.data["results"]]
        self.assertEqual(titles, ["Django guide", "Notes", "Recipes"])

    def test_bad_filter_values_are_400(self):
        for query in ("workspace=abc", "status=nope", "created_before=yesterday"):
            self.assertEqual(self.client.get(f"/api/documents/?{query}").status_code, 400, query)
