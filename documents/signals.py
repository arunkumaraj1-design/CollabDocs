"""Audit every Document create/update.

Django sets ``instance._state.adding`` to False *before* post_save fires, so reading
it there would report every save as an update. We capture it in pre_save instead.

Signals run synchronously inside the caller's transaction, so the audit row is
rolled back together with the document if anything later in the block fails.
"""

from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from audit.models import AuditLog

from .models import Document


@receiver(pre_save, sender=Document, dispatch_uid="documents.remember_adding")
def remember_adding(sender, instance, **kwargs):
    instance._was_adding = instance._state.adding


@receiver(post_save, sender=Document, dispatch_uid="documents.audit_save")
def audit_document_save(sender, instance, raw=False, **kwargs):
    if raw:  # loading fixtures
        return
    adding = instance._was_adding
    actor = instance.created_by if adding else (instance.updated_by or instance.created_by)
    # Extra context set by a service (e.g. a restore); popped so it is used only once.
    extra = instance.__dict__.pop("_audit_details", {})
    AuditLog.objects.create(
        actor=actor,
        action=AuditLog.Action.CREATED if adding else AuditLog.Action.UPDATED,
        model_name="Document",
        object_id=instance.pk,
        workspace_id=instance.workspace_id,
        details={"title": instance.title, **extra},
    )
