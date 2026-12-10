"""Single source of truth for "who can see and change what"."""

from django.db.models import OuterRef, Subquery

from .models import WorkspaceMember

ADMIN = WorkspaceMember.Role.ADMIN
EDIT_ROLES = (WorkspaceMember.Role.ADMIN, WorkspaceMember.Role.EDITOR)


def member_workspace_ids(user):
    """IDs of active workspaces the user belongs to (usable as a subquery)."""
    return WorkspaceMember.objects.filter(user=user, workspace__is_active=True).values_list(
        "workspace_id", flat=True
    )


def role_in(user, workspace_id):
    return (
        WorkspaceMember.objects.filter(user=user, workspace_id=workspace_id)
        .values_list("role", flat=True)
        .first()
    )


def role_subquery(user, workspace_ref):
    """Annotation that attaches the user's role to each row without extra queries."""
    return Subquery(
        WorkspaceMember.objects.filter(user=user, workspace_id=OuterRef(workspace_ref)).values("role")[:1]
    )
