"""
Document audit trail.

A post_save receiver writes an AuditLog row every time a Document is saved.
Signals run synchronously inside Document.save(), so when the save happens
inside transaction.atomic() (as it does in the views), the audit entry is part
of the same transaction and is rolled back together with it.

About instance._state.adding: Django sets it to False *before* sending
post_save, so reading it inside the post_save handler would always say
"updated". We therefore read it in pre_save, while it still reflects whether
this save is an INSERT, and stash the result on the instance for post_save.
"""

from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from .models import AuditLog, Document


@receiver(pre_save, sender=Document)
def capture_document_adding_state(sender, instance, **kwargs):
    instance._audit_is_new = instance._state.adding


@receiver(post_save, sender=Document)
def write_document_audit_log(sender, instance, created, **kwargs):
    is_new = getattr(instance, "_audit_is_new", created)
    # The views set `_actor` to the user who made the change (saved_by on update).
    # Otherwise the actor is the document's creator, as the brief specifies.
    actor = getattr(instance, "_actor", None) or instance.created_by
    AuditLog.objects.create(
        actor=actor,
        action=AuditLog.Action.CREATED if is_new else AuditLog.Action.UPDATED,
        model_name="Document",
        object_id=str(instance.pk),
    )


@receiver(post_delete, sender=Document)
def write_document_delete_audit_log(sender, instance, **kwargs):
    AuditLog.objects.create(
        actor=getattr(instance, "_actor", None) or instance.created_by,
        action=AuditLog.Action.DELETED,
        model_name="Document",
        object_id=str(instance.pk),
    )
