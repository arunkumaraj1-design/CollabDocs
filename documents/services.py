from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound

from audit.models import AuditLog
from audit.services import record
from core.exceptions import Conflict

from .models import Comment, Document, DocumentVersion, Tag
from .rules import check_status_transition


def _save_with_version(document, actor):
    """Save a document and snapshot it. Must be called inside transaction.atomic()."""
    document.updated_by = actor
    document.save()  # fires the audit signal
    DocumentVersion.objects.create(
        document=document,
        version_number=document.versions.count() + 1,
        title=document.title,
        content=document.content,
        created_by=actor,
    )


def create_document(actor, **data):
    with transaction.atomic():
        document = Document(created_by=actor, **data)
        _save_with_version(document, actor)
    return document


def update_document(document_id, actor, changes, audit_details=None):
    with transaction.atomic():
        # Row lock: concurrent writers queue here, so versions.count() + 1 cannot collide
        # and one writer cannot overwrite another's fields with stale values.
        try:
            document = Document.objects.select_for_update().get(pk=document_id)
        except Document.DoesNotExist:
            raise NotFound("Document not found.")
        if "status" in changes:
            check_status_transition(document.status, changes["status"])
        for field, value in changes.items():
            setattr(document, field, value)
        if audit_details:
            document._audit_details = audit_details
        _save_with_version(document, actor)
    return document


def restore_version(document, actor, version_number):
    try:
        version = document.versions.get(version_number=version_number)
    except DocumentVersion.DoesNotExist:
        raise NotFound(f"This document has no version {version_number}.")
    # Restoring never rewrites history: it creates a new version with the old text.
    return update_document(
        document.pk,
        actor,
        {"title": version.title, "content": version.content},
        audit_details={"restored_from_version": version_number},
    )


def delete_document(document, actor):
    with transaction.atomic():
        record(actor, AuditLog.Action.DELETED, document, workspace=document.workspace, title=document.title)
        document.delete()


def assign_tag(document, actor, tag):
    with transaction.atomic():
        # Lock the document so two identical requests cannot both pass the check.
        Document.objects.select_for_update().filter(pk=document.pk).values_list("pk", flat=True).first()
        if Document.tags.through.objects.filter(document_id=document.pk, tag_id=tag.pk).exists():
            raise Conflict("This tag is already assigned to the document.")
        document.tags.add(tag)
        record(actor, AuditLog.Action.TAG_ADDED, document, workspace=document.workspace, tag=tag.name)


def unassign_tag(document, actor, tag_id):
    with transaction.atomic():
        try:
            tag = Tag.objects.get(pk=tag_id, documents=document)
        except Tag.DoesNotExist:
            raise NotFound("This tag is not assigned to the document.")
        document.tags.remove(tag)
        record(actor, AuditLog.Action.TAG_REMOVED, document, workspace=document.workspace, tag=tag.name)


def create_comment(actor, **data):
    with transaction.atomic():
        comment = Comment.objects.create(user=actor, **data)
        record(actor, AuditLog.Action.CREATED, comment, workspace=comment.document.workspace)
    return comment


def update_comment(comment, actor, changes):
    with transaction.atomic():
        for field, value in changes.items():
            setattr(comment, field, value)
        comment.save()
        record(actor, AuditLog.Action.UPDATED, comment, workspace=comment.document.workspace)
    return comment


def delete_comment(comment, actor):
    with transaction.atomic():
        record(actor, AuditLog.Action.DELETED, comment, workspace=comment.document.workspace)
        comment.delete()  # replies survive and become top-level (SET_NULL)


def save_tag(actor, action, serializer, **extra):
    """Create or update a tag, reporting a duplicate name as 409."""
    try:
        with transaction.atomic():
            tag = serializer.save(**extra)
            record(actor, action, tag, name=tag.name)
    except IntegrityError:
        raise Conflict("A tag with this name already exists.")
    return tag


def delete_tag(tag, actor):
    with transaction.atomic():
        record(actor, AuditLog.Action.DELETED, tag, name=tag.name)
        tag.delete()
