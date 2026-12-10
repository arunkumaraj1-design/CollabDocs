"""Break things on purpose and check nothing partial is left behind."""

import threading
from unittest import mock

from django.db import connection
from django.test import TransactionTestCase

from audit.models import AuditLog
from documents.models import Document, DocumentVersion, Tag
from documents.services import create_document, update_document
from workspaces.models import Workspace, WorkspaceMember
from workspaces.services import create_workspace

from .base import BaseAPITestCase, make_user

BOOM = RuntimeError("simulated failure")


class RollbackTests(BaseAPITestCase):
    def counts(self):
        return [
            model.objects.count()
            for model in (Workspace, WorkspaceMember, Document, DocumentVersion, AuditLog, Tag)
        ]

    def assert_rolls_back(self, target, request):
        before = self.counts()
        self.client.raise_request_exception = False
        with mock.patch(target, side_effect=BOOM), self.assertLogs("django.request", "ERROR"):
            response = request()
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.counts(), before)

    def test_workspace_creation_rolls_back_when_membership_fails(self):
        self.login(self.admin)
        self.assert_rolls_back(
            "workspaces.services.WorkspaceMember.objects.create",
            lambda: self.client.post("/api/workspaces/", {"name": "Doomed"}),
        )

    def test_workspace_creation_rolls_back_when_audit_fails(self):
        self.login(self.admin)
        self.assert_rolls_back(
            "workspaces.services.record",
            lambda: self.client.post("/api/workspaces/", {"name": "Doomed"}),
        )

    def test_document_creation_rolls_back_when_version_fails(self):
        self.login(self.editor)
        self.assert_rolls_back(
            "documents.services.DocumentVersion.objects.create",
            lambda: self.client.post(
                "/api/documents/", {"workspace": str(self.workspace.pk), "title": "Doomed"}
            ),
        )

    def test_document_update_rolls_back_including_signal_audit_entry(self):
        document = self.make_document()
        self.login(self.editor)
        self.assert_rolls_back(
            "documents.services.DocumentVersion.objects.create",
            lambda: self.client.patch(f"/api/documents/{document.pk}/", {"title": "Doomed"}),
        )
        document.refresh_from_db()
        self.assertEqual(document.title, "Design notes")

    def test_document_deletion_rolls_back_audit_entry(self):
        document = self.make_document()
        self.login(self.admin)
        self.assert_rolls_back(
            "documents.models.Document.delete",
            lambda: self.client.delete(f"/api/documents/{document.pk}/"),
        )


class ConcurrentVersioningTests(TransactionTestCase):
    """Real parallel transactions, to prove the row lock keeps numbering sequential."""

    def test_parallel_updates_get_unique_sequential_numbers(self):
        user = make_user("writer")
        workspace = create_workspace(user, name="Busy")
        document = create_document(user, workspace=workspace, title="Start")
        writers = 8
        barrier = threading.Barrier(writers)
        errors = []

        def write(index):
            try:
                barrier.wait(timeout=30)
                update_document(document.pk, user, {"content": f"writer {index}"})
            except Exception as exc:  # surfaced by the assertion below
                errors.append(exc)
            finally:
                connection.close()

        threads = [threading.Thread(target=write, args=(i,)) for i in range(writers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)

        self.assertEqual(errors, [])
        numbers = sorted(document.versions.values_list("version_number", flat=True))
        self.assertEqual(numbers, list(range(1, writers + 2)))
