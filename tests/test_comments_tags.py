from audit.models import AuditLog
from documents.models import Comment, Tag
from workspaces.models import WorkspaceMember
from workspaces.services import add_member, create_workspace

from .base import BaseAPITestCase


class CommentTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.document = self.make_document()

    def post(self, content="Looks good", **extra):
        return self.client.post(
            "/api/comments/", {"document": str(self.document.pk), "content": content, **extra}
        )

    def test_comment_and_threaded_replies(self):
        self.login(self.editor)
        root = self.post("root")
        self.assertEqual(root.status_code, 201, root.data)
        self.assertIsNone(root.data["parent"])
        reply = self.post("reply", parent=root.data["id"])
        self.assertEqual(reply.status_code, 201, reply.data)
        self.post("nested", parent=reply.data["id"])

        thread = self.client.get(f"/api/comments/{root.data['id']}/").data
        self.assertEqual(thread["reply_count"], 1)
        self.assertEqual(thread["replies"][0]["content"], "reply")
        self.assertEqual(thread["replies"][0]["replies"][0]["content"], "nested")

        top = self.client.get(f"/api/comments/?document={self.document.pk}&top_level=true")
        self.assertEqual(top.data["count"], 1)
        self.assertEqual(top.data["results"][0]["reply_count"], 1)
        self.assertEqual(self.client.get("/api/comments/?search=NEST").data["count"], 1)

    def test_parent_must_be_on_same_document(self):
        other = Comment.objects.create(document=self.make_document(), user=self.editor, content="x")
        self.login(self.editor)
        response = self.post(parent=str(other.pk))
        self.assertEqual(response.status_code, 400)
        self.assertIn("parent", response.data)

    def test_parent_cannot_be_changed(self):
        first = Comment.objects.create(document=self.document, user=self.editor, content="a")
        second = Comment.objects.create(document=self.document, user=self.editor, content="b")
        self.login(self.editor)
        response = self.client.patch(f"/api/comments/{second.pk}/", {"parent": str(first.pk)})
        self.assertEqual(response.status_code, 400)

    def test_viewer_reads_but_cannot_comment(self):
        Comment.objects.create(document=self.document, user=self.editor, content="a")
        self.login(self.viewer)
        self.assertEqual(self.client.get("/api/comments/").data["count"], 1)
        self.assertEqual(self.post().status_code, 403)

    def test_outsider_sees_nothing_and_cannot_comment(self):
        comment = Comment.objects.create(document=self.document, user=self.editor, content="a")
        self.login(self.outsider)
        self.assertEqual(self.client.get("/api/comments/").data["count"], 0)
        self.assertEqual(self.client.get(f"/api/comments/{comment.pk}/").status_code, 404)
        self.assertEqual(self.post().status_code, 400)

    def test_only_author_edits_admin_may_delete(self):
        comment = Comment.objects.create(document=self.document, user=self.editor, content="a")
        url = f"/api/comments/{comment.pk}/"
        self.login(self.admin)
        self.assertEqual(self.client.patch(url, {"content": "changed"}).status_code, 403)
        self.login(self.editor)
        put = self.client.put(url, {"content": "changed"})
        self.assertEqual(put.status_code, 200, put.data)
        self.login(self.viewer)
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.login(self.admin)
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_deleting_parent_keeps_replies(self):
        root = Comment.objects.create(document=self.document, user=self.editor, content="root")
        reply = Comment.objects.create(document=self.document, user=self.editor, content="r", parent=root)
        self.login(self.editor)
        self.assertEqual(self.client.delete(f"/api/comments/{root.pk}/").status_code, 204)
        reply.refresh_from_db()
        self.assertIsNone(reply.parent)

    def test_blank_comment_rejected(self):
        self.login(self.editor)
        self.assertEqual(self.post("   ").status_code, 400)


class TagTests(BaseAPITestCase):
    def test_crud_normalises_name(self):
        self.login(self.editor)
        created = self.client.post("/api/tags/", {"name": " Python "})
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["name"], "python")
        url = f"/api/tags/{created.data['id']}/"
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.put(url, {"name": "py"}).data["name"], "py")
        self.assertEqual(self.client.get("/api/tags/?search=p").data["count"], 1)
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_duplicate_name_is_409(self):
        self.login(self.editor)
        self.client.post("/api/tags/", {"name": "python"})
        response = self.client.post("/api/tags/", {"name": "PYTHON"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Tag.objects.count(), 1)

    def test_invalid_names(self):
        self.login(self.editor)
        for name in ("", "a", "a,b"):
            self.assertEqual(self.client.post("/api/tags/", {"name": name}).status_code, 400, name)

    def test_assign_list_remove(self):
        document = self.make_document()
        tag = Tag.objects.create(name="python", created_by=self.editor)
        base = f"/api/documents/{document.pk}/tags/"
        self.login(self.editor)
        added = self.client.post(base, {"tag_id": str(tag.pk)})
        self.assertEqual(added.status_code, 201, added.data)
        self.assertEqual([t["name"] for t in added.data], ["python"])
        self.assertEqual(self.client.post(base, {"tag_id": str(tag.pk)}).status_code, 409)
        self.assertEqual(len(self.client.get(base).data), 1)
        self.assertEqual(self.client.get(f"/api/tags/{tag.pk}/").data["document_count"], 1)
        self.assertEqual(self.client.delete(f"{base}{tag.pk}/").status_code, 204)
        self.assertEqual(self.client.delete(f"{base}{tag.pk}/").status_code, 404)
        self.assertEqual(
            set(AuditLog.objects.filter(object_id=document.pk, action__startswith="tag_")
                .values_list("action", flat=True)),
            {"tag_added", "tag_removed"},
        )

    def test_unknown_tag_rejected(self):
        document = self.make_document()
        self.login(self.editor)
        response = self.client.post(
            f"/api/documents/{document.pk}/tags/", {"tag_id": "00000000-0000-0000-0000-000000000000"}
        )
        self.assertEqual(response.status_code, 400)

    def test_only_creator_can_change_tag(self):
        tag = Tag.objects.create(name="python", created_by=self.editor)
        self.login(self.outsider)
        self.assertEqual(self.client.patch(f"/api/tags/{tag.pk}/", {"name": "evil"}).status_code, 403)
        self.assertEqual(self.client.delete(f"/api/tags/{tag.pk}/").status_code, 403)

    def test_creator_cannot_delete_tag_used_elsewhere(self):
        tag = Tag.objects.create(name="python", created_by=self.outsider)
        self.make_document().tags.add(tag)
        self.login(self.outsider)
        self.assertEqual(self.client.delete(f"/api/tags/{tag.pk}/").status_code, 403)
        # ...and the usage count does not reveal documents they cannot see.
        self.assertEqual(self.client.get(f"/api/tags/{tag.pk}/").data["document_count"], 0)

    def test_creator_who_can_edit_everywhere_may_delete(self):
        tag = Tag.objects.create(name="python", created_by=self.outsider)
        add_member(self.workspace, self.admin, self.outsider, WorkspaceMember.Role.EDITOR)
        create_workspace(self.outsider, name="Own space")
        self.make_document().tags.add(tag)
        self.login(self.outsider)
        self.assertEqual(self.client.delete(f"/api/tags/{tag.pk}/").status_code, 204)


class DocumentSummaryTests(BaseAPITestCase):
    def test_summary_counts_are_not_inflated_by_joins(self):
        document = self.make_document(content="one two three")
        for name in ("aa", "bb", "cc"):
            document.tags.add(Tag.objects.create(name=name))
        root = Comment.objects.create(document=document, user=self.editor, content="a")
        Comment.objects.create(document=document, user=self.admin, content="b", parent=root)
        self.login(self.admin)
        self.client.patch(f"/api/documents/{document.pk}/", {"title": "New"})
        data = self.client.get(f"/api/documents/{document.pk}/summary/").data
        expected = {
            "version_count": 2,
            "latest_version": 2,
            "contributor_count": 2,
            "comment_count": 2,
            "reply_count": 1,
            "tag_count": 3,
            "word_count": 3,
        }
        self.assertEqual({key: data[key] for key in expected}, expected)
        self.assertEqual(data["activity"], {"created": 1, "updated": 1})
