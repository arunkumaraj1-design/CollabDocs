from unittest import mock

from rest_framework.test import APITestCase

from accounts.models import User
from documents.services import create_document
from workspaces.models import WorkspaceMember
from workspaces.services import add_member, create_workspace

PASSWORD = "Str0ng-Test-Passw0rd!"


def make_user(username):
    return User.objects.create_user(username=username, email=f"{username}@example.com", password=PASSWORD)


class BaseAPITestCase(APITestCase):
    """A workspace with an admin (owner), an editor, a viewer, plus an outsider."""

    def setUp(self):
        # Keep the request-logging middleware from flooding the test output.
        patcher = mock.patch("core.middleware.print", create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.admin = make_user("admin_user")
        self.editor = make_user("editor_user")
        self.viewer = make_user("viewer_user")
        self.outsider = make_user("outsider_user")
        self.workspace = create_workspace(self.admin, name="Engineering")
        add_member(self.workspace, self.admin, self.editor, WorkspaceMember.Role.EDITOR)
        add_member(self.workspace, self.admin, self.viewer, WorkspaceMember.Role.VIEWER)

    def login(self, user):
        self.client.force_authenticate(user)

    def make_document(self, **kwargs):
        data = {"workspace": self.workspace, "title": "Design notes", "content": "First draft"}
        data.update(kwargs)
        return create_document(self.editor, **data)
