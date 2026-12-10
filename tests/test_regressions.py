"""Defects found in review, kept fixed."""

from types import SimpleNamespace

from documents.models import Comment, Document
from documents.serializers import MAX_THREAD_DEPTH, DocumentSerializer
from documents.services import update_document
from workspaces.models import Workspace
from workspaces.services import deactivate_workspace, update_workspace

from .base import BaseAPITestCase


class NullByteTests(BaseAPITestCase):
    def test_null_byte_in_text_filters_is_400_not_500(self):
        self.login(self.admin)
        for url in (
            "/api/workspaces/?search=%00",
            f"/api/workspaces/{self.workspace.pk}/members/?search=%00",
            "/api/documents/?search=%00",
            "/api/documents/?tag=%00",
            "/api/comments/?search=%00",
            "/api/tags/?search=%00",
            "/api/audit-logs/?model_name=%00",
            "/api/audit-logs/summary/?model_name=%00",
        ):
            self.assertEqual(self.client.get(url).status_code, 400, url)


class DeepThreadTests(BaseAPITestCase):
    def test_very_deep_thread_can_still_be_read(self):
        document = self.make_document()
        root = parent = Comment.objects.create(document=document, user=self.editor, content="root")
        for _ in range(200):
            parent = Comment.objects.create(document=document, user=self.editor, content="r", parent=parent)
        self.login(self.viewer)
        response = self.client.get(f"/api/comments/{root.pk}/")
        self.assertEqual(response.status_code, 200)
        node, depth = response.data, 0
        while node["replies"]:
            node, depth = node["replies"][0], depth + 1
        self.assertEqual(depth, MAX_THREAD_DEPTH)
        # The cut-off point says there is more, and it can be fetched from there.
        self.assertEqual(node["reply_count"], 1)
        self.assertTrue(self.client.get(f"/api/comments/{node['id']}/").data["replies"])


class StaleWriteTests(BaseAPITestCase):
    def test_editor_cannot_republish_with_a_stale_status(self):
        document = self.make_document(status="published")
        serializer = DocumentSerializer(
            instance=Document.objects.get(pk=document.pk),
            data={"title": "edit", "status": "published"},
            partial=True,
            context={"request": SimpleNamespace(user=self.editor, method="PATCH")},
        )
        serializer.is_valid(raise_exception=True)
        update_document(document.pk, self.admin, {"status": "draft"})  # lands first
        update_document(document.pk, self.editor, serializer.validated_data)
        document.refresh_from_db()
        self.assertEqual((document.status, document.title), ("draft", "edit"))

    def test_late_workspace_update_does_not_undo_a_delete(self):
        stale = Workspace.objects.get(pk=self.workspace.pk)
        deactivate_workspace(Workspace.objects.get(pk=self.workspace.pk), self.admin)
        update_workspace(stale, self.admin, {"description": "late write"})
        self.assertFalse(Workspace.objects.get(pk=stale.pk).is_active)
