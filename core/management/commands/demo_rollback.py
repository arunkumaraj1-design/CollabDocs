"""Deliberately break two transactions and show that nothing partial is saved."""

import uuid
from unittest import mock

from django.core.management.base import BaseCommand

from accounts.models import User
from audit.models import AuditLog
from documents.models import Document, DocumentVersion
from documents.services import create_document, update_document
from workspaces.models import Workspace, WorkspaceMember
from workspaces.services import create_workspace


class Command(BaseCommand):
    help = "Demonstrate transaction rollback for workspace creation and document versioning."

    def counts(self):
        return {
            "workspaces": Workspace.objects.count(),
            "members": WorkspaceMember.objects.count(),
            "documents": Document.objects.count(),
            "versions": DocumentVersion.objects.count(),
            "audit_logs": AuditLog.objects.count(),
        }

    def attempt(self, title, target, action):
        before = self.counts()
        self.stdout.write(self.style.MIGRATE_HEADING(f"\n{title}"))
        self.stdout.write(f"  before: {before}")
        try:
            with mock.patch(target, side_effect=RuntimeError("simulated failure")):
                action()
        except RuntimeError as exc:
            self.stdout.write(f"  raised: {exc}")
        after = self.counts()
        self.stdout.write(f"  after:  {after}")
        if before == after:
            self.stdout.write(self.style.SUCCESS("  ROLLED BACK: nothing was saved."))
        else:
            self.stdout.write(self.style.ERROR("  FAILED: partial data was saved."))

    def handle(self, *args, **options):
        name = f"rollback_demo_{uuid.uuid4().hex[:8]}"
        user = User.objects.create_user(username=name, email=f"{name}@example.com")
        workspace = None
        try:
            self.attempt(
                "1. Create a workspace; adding the owner as admin fails",
                "workspaces.services.WorkspaceMember.objects.create",
                lambda: create_workspace(user, name="Should never exist"),
            )

            workspace = create_workspace(user, name="Rollback demo")
            document = create_document(user, workspace=workspace, title="Original", content="v1")
            self.attempt(
                "2. Update a document; saving the version fails after the document "
                "and its audit log were written",
                "documents.services.DocumentVersion.objects.create",
                lambda: update_document(document.pk, user, {"title": "Changed"}),
            )
            document.refresh_from_db()
            self.stdout.write(f"  document title is still: {document.title!r}")
        finally:
            # Remove the demo data so the command can be run repeatedly.
            if workspace is not None:
                AuditLog.objects.filter(workspace=workspace).delete()
                workspace.delete()
            user.delete()
