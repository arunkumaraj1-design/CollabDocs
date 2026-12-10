from django.db import IntegrityError, transaction

from audit.models import AuditLog
from audit.services import record
from core.exceptions import Conflict

from .models import Workspace, WorkspaceMember


def create_workspace(owner, **data):
    """Workspace, owner membership and audit entry succeed or fail together."""
    with transaction.atomic():
        workspace = Workspace.objects.create(owner=owner, **data)
        WorkspaceMember.objects.create(
            workspace=workspace, user=owner, role=WorkspaceMember.Role.ADMIN
        )
        record(owner, AuditLog.Action.CREATED, workspace, workspace=workspace, name=workspace.name)
    return workspace


def update_workspace(workspace, actor, changes):
    with transaction.atomic():
        for field, value in changes.items():
            setattr(workspace, field, value)
        # Only the edited columns, so a concurrent delete (is_active) is not undone.
        workspace.save(update_fields=[*changes, "updated_at"])
        record(actor, AuditLog.Action.UPDATED, workspace, workspace=workspace, fields=sorted(changes))
    return workspace


def deactivate_workspace(workspace, actor):
    """Soft delete: data is kept, but the workspace disappears from the API."""
    with transaction.atomic():
        workspace.is_active = False
        workspace.save(update_fields=["is_active", "updated_at"])
        record(actor, AuditLog.Action.DELETED, workspace, workspace=workspace, name=workspace.name)


def add_member(workspace, actor, user, role):
    try:
        with transaction.atomic():
            member = WorkspaceMember.objects.create(workspace=workspace, user=user, role=role)
            record(
                actor, AuditLog.Action.MEMBER_ADDED, member,
                workspace=workspace, user_id=str(user.pk), role=role,
            )
    except IntegrityError:
        # unique_workspace_member fired; the atomic block has already rolled back.
        raise Conflict("This user is already a member of the workspace.")
    return member


def change_member_role(member, actor, role):
    if member.user_id == member.workspace.owner_id:
        raise Conflict("The workspace owner's role cannot be changed.")
    with transaction.atomic():
        previous = member.role
        member.role = role
        member.save(update_fields=["role"])
        record(
            actor, AuditLog.Action.MEMBER_ROLE_CHANGED, member,
            workspace=member.workspace, user_id=str(member.user_id), old=previous, new=role,
        )
    return member


def remove_member(member, actor):
    if member.user_id == member.workspace.owner_id:
        raise Conflict("The workspace owner cannot be removed.")
    with transaction.atomic():
        record(
            actor, AuditLog.Action.MEMBER_REMOVED, member,
            workspace=member.workspace, user_id=str(member.user_id), role=member.role,
        )
        member.delete()
