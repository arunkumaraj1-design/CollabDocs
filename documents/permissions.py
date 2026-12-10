from rest_framework.permissions import SAFE_METHODS, BasePermission

from workspaces.access import ADMIN, EDIT_ROLES, role_in
from workspaces.models import WorkspaceMember


class DocumentPermission(BasePermission):
    """Members read; admins and editors write; only admins delete a document."""

    def has_object_permission(self, request, view, document):
        role = role_in(request.user, document.workspace_id)
        if request.method in SAFE_METHODS:
            return role is not None
        # Deleting the document itself, as opposed to removing a tag from it.
        if view.action == "destroy":
            self.message = "Only workspace admins can delete documents."
            return role == ADMIN
        self.message = "Viewers cannot modify documents."
        return role in EDIT_ROLES


class CommentPermission(BasePermission):
    """Authors (while still editor or admin) edit; admins may also delete."""

    def has_object_permission(self, request, view, comment):
        role = role_in(request.user, comment.document.workspace_id)
        if request.method in SAFE_METHODS:
            return role is not None
        is_author = comment.user_id == request.user.pk
        if request.method == "DELETE":
            self.message = "Only the author or a workspace admin can delete this comment."
            return role == ADMIN or (is_author and role in EDIT_ROLES)
        self.message = "Only the author can edit this comment."
        return is_author and role in EDIT_ROLES


class TagPermission(BasePermission):
    """Tags are shared across workspaces, so changing one is tightly limited."""

    def has_object_permission(self, request, view, tag):
        if request.method in SAFE_METHODS:
            return True
        if tag.created_by_id != request.user.pk:
            self.message = "Only the user who created this tag can change or delete it."
            return False
        editable = WorkspaceMember.objects.filter(
            user=request.user, role__in=EDIT_ROLES
        ).values_list("workspace_id", flat=True)
        if tag.documents.exclude(workspace_id__in=editable).exists():
            self.message = "This tag is used on documents in workspaces you cannot edit."
            return False
        return True
