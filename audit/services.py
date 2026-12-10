from .models import AuditLog


def record(actor, action, instance, workspace=None, **details):
    """Write an audit entry.

    Call this inside the same transaction.atomic() block as the change it describes.
    Document create/update is NOT recorded here: the post_save signal owns that.
    """
    return AuditLog.objects.create(
        actor=actor,
        action=action,
        model_name=type(instance).__name__,
        object_id=instance.pk,
        workspace=workspace,
        details=details,
    )
