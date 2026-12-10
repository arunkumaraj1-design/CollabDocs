from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from accounts.serializers import UserSummarySerializer
from workspaces.access import ADMIN, EDIT_ROLES, member_workspace_ids, role_in
from workspaces.models import Workspace

from .access import accessible_documents
from .models import Comment, Document, DocumentVersion, Tag
from .rules import check_status_transition


class TagSerializer(serializers.ModelSerializer):
    document_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Tag
        fields = ["id", "name", "description", "document_count", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_name(self, value):
        value = value.strip().lower()
        if len(value) < 2:
            raise serializers.ValidationError("Tag name must be at least 2 characters.")
        if "," in value:
            raise serializers.ValidationError("Tag names cannot contain commas.")
        return value


class DocumentSerializer(serializers.ModelSerializer):
    workspace = serializers.PrimaryKeyRelatedField(queryset=Workspace.objects.none(), required=False)
    workspace_name = serializers.CharField(source="workspace.name", read_only=True)
    created_by = UserSummarySerializer(read_only=True)
    updated_by = UserSummarySerializer(read_only=True)
    tags = serializers.SerializerMethodField()
    version_count = serializers.IntegerField(read_only=True)
    comment_count = serializers.IntegerField(read_only=True)
    can_edit = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = [
            "id", "workspace", "workspace_name", "title", "content", "status", "tags",
            "created_by", "updated_by", "version_count", "comment_count", "can_edit",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get("request")
        if request is not None:
            # A workspace you don't belong to looks exactly like one that doesn't exist.
            fields["workspace"].queryset = Workspace.objects.filter(
                id__in=member_workspace_ids(request.user)
            )
        return fields

    def get_tags(self, document):
        return [{"id": str(tag.pk), "name": tag.name} for tag in document.tags.all()]

    def get_can_edit(self, document):
        # my_role is annotated by the viewset, so this costs no query in lists.
        return getattr(document, "my_role", None) in EDIT_ROLES

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Title cannot be blank.")
        return value

    def validate(self, attrs):
        user = self.context["request"].user
        document = self.instance
        if document is None:
            workspace = attrs.get("workspace")
            if workspace is None:
                raise serializers.ValidationError({"workspace": "This field is required."})
        else:
            workspace = document.workspace
            if "workspace" in attrs and attrs.pop("workspace").pk != workspace.pk:
                raise serializers.ValidationError(
                    {"workspace": "A document cannot be moved to another workspace."}
                )

        role = role_in(user, workspace.pk)
        if role not in EDIT_ROLES:
            raise PermissionDenied("Viewers cannot create or modify documents.")

        current = document.status if document else Document.Status.DRAFT
        new = attrs.get("status", current)
        if new != current:
            check_status_transition(current, new)
            if role != ADMIN:
                raise PermissionDenied("Only workspace admins can change a document's status.")
        elif document is not None:
            # Never write back an unchanged status: an admin may change it before we lock
            # the row, and this request was not permission-checked for changing it.
            attrs.pop("status", None)
        return attrs


class DocumentVersionSerializer(serializers.ModelSerializer):
    created_by = UserSummarySerializer(read_only=True)

    class Meta:
        model = DocumentVersion
        fields = ["id", "version_number", "title", "content", "created_by", "created_at"]
        read_only_fields = fields


class RestoreVersionSerializer(serializers.Serializer):
    version_number = serializers.IntegerField(min_value=1, max_value=2147483647)


class AssignTagSerializer(serializers.Serializer):
    tag_id = serializers.PrimaryKeyRelatedField(
        source="tag",
        queryset=Tag.objects.all(),
        error_messages={"does_not_exist": "No tag exists with this ID."},
    )


class CommentSerializer(serializers.ModelSerializer):
    document = serializers.PrimaryKeyRelatedField(queryset=Document.objects.none(), required=False)
    parent = serializers.PrimaryKeyRelatedField(
        queryset=Comment.objects.none(), required=False, allow_null=True
    )
    user = UserSummarySerializer(read_only=True)
    reply_count = serializers.SerializerMethodField()

    class Meta:
        model = Comment
        fields = ["id", "document", "parent", "user", "content", "reply_count", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get("request")
        # Only needed when validating input; skip the work when just rendering.
        if request is not None and request.method in ("POST", "PUT", "PATCH"):
            documents = accessible_documents(request.user)
            fields["document"].queryset = documents
            fields["parent"].queryset = Comment.objects.filter(
                document_id__in=documents.values_list("id", flat=True)
            )
        return fields

    def get_reply_count(self, comment):
        if hasattr(comment, "reply_count"):
            return comment.reply_count
        return comment.replies.count()

    def validate_content(self, value):
        if not value.strip():
            raise serializers.ValidationError("Comment cannot be blank.")
        return value

    def validate(self, attrs):
        comment = self.instance
        if comment is not None:
            if "document" in attrs and attrs.pop("document").pk != comment.document_id:
                raise serializers.ValidationError({"document": "A comment cannot be moved."})
            if "parent" in attrs:
                if getattr(attrs.pop("parent"), "pk", None) != comment.parent_id:
                    raise serializers.ValidationError({"parent": "A comment's parent cannot be changed."})
            return attrs

        document = attrs.get("document")
        if document is None:
            raise serializers.ValidationError({"document": "This field is required."})
        if role_in(self.context["request"].user, document.workspace_id) not in EDIT_ROLES:
            raise PermissionDenied("Viewers cannot comment.")
        parent = attrs.get("parent")
        if parent is not None and parent.document_id != document.pk:
            raise serializers.ValidationError(
                {"parent": "The parent comment belongs to a different document."}
            )
        return attrs


# Nesting is serialised recursively, so it has to stop somewhere. A client can fetch a
# deeper comment directly to see the rest of its thread.
MAX_THREAD_DEPTH = 50


class CommentThreadSerializer(CommentSerializer):
    """A comment with its reply tree, built from one pre-fetched query."""

    replies = serializers.SerializerMethodField()

    class Meta(CommentSerializer.Meta):
        fields = CommentSerializer.Meta.fields + ["replies"]

    def get_reply_count(self, comment):
        return len(self.context["children"].get(comment.pk, []))

    def get_replies(self, comment):
        depth = self.context.get("depth", 0)
        if depth >= MAX_THREAD_DEPTH:
            return []
        children = self.context["children"].get(comment.pk, [])
        context = {**self.context, "depth": depth + 1}
        return CommentThreadSerializer(children, many=True, context=context).data
