"""N+1 guard: a list endpoint must use the same number of queries for 1 row or 10."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

from documents.models import Comment, Tag
from documents.services import update_document
from workspaces.models import WorkspaceMember
from workspaces.services import add_member, create_workspace

from .base import BaseAPITestCase, make_user


class QueryCountTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.document = self.make_document()
        self.root = Comment.objects.create(document=self.document, user=self.editor, content="root")
        self.document.tags.add(Tag.objects.create(name="seed"))
        self.login(self.admin)
        self.serial = 0

    def grow(self):
        """Add more of everything, owned by different users."""
        for _ in range(6):
            self.serial += 1
            user = make_user(f"extra{self.serial}")
            add_member(self.workspace, self.admin, user, WorkspaceMember.Role.EDITOR)
            create_workspace(self.admin, name=f"Space {self.serial}")
            document = self.make_document(title=f"Doc {self.serial}")
            tag = Tag.objects.create(name=f"tag{self.serial}")
            document.tags.add(tag)
            self.document.tags.add(tag)
            Comment.objects.create(document=self.document, user=user, content="reply", parent=self.root)
            update_document(self.document.pk, user, {"content": f"edit {self.serial}"})

    def query_count(self, url):
        with CaptureQueriesContext(connection) as context:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return len(context)

    def test_query_counts_do_not_grow_with_data(self):
        doc = f"/api/documents/{self.document.pk}/"
        urls = [
            "/api/workspaces/",
            f"/api/workspaces/{self.workspace.pk}/",
            f"/api/workspaces/{self.workspace.pk}/members/",
            f"/api/workspaces/{self.workspace.pk}/stats/",
            "/api/documents/",
            doc,
            doc + "versions/",
            doc + "summary/",
            doc + "tags/",
            "/api/comments/",
            f"/api/comments/{self.root.pk}/",
            "/api/tags/",
            "/api/audit-logs/",
        ]
        small = {url: self.query_count(url) for url in urls}
        self.grow()
        large = {url: self.query_count(url) for url in urls}
        self.assertEqual(small, large)
