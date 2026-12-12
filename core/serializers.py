import re

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from .exceptions import Conflict
from .models import AuditLog, Comment, Document, DocumentVersion, Tag, User, Workspace, WorkspaceMember

PHONE_RE = re.compile(r"^\+?\d{7,14}$")


def related_field(queryset, label, **kwargs):
    """PrimaryKeyRelatedField with a clear 'does not exist' message."""
    return serializers.PrimaryKeyRelatedField(
        queryset=queryset,
        error_messages={
            "does_not_exist": f"{label} with id '{{pk_value}}' does not exist.",
            "incorrect_type": f"{label} id must be a UUID string.",
        },
        **kwargs,
    )


def member_role(workspace, user):
    """The user's role in the workspace, or None if they are not a member."""
    return (
        WorkspaceMember.objects.filter(workspace=workspace, user=user)
        .values_list("role", flat=True)
        .first()
    )


# --------------------------------------------------------------------------- #
# Users
# --------------------------------------------------------------------------- #


class UserSummarySerializer(serializers.ModelSerializer):
    """Compact, read-only user representation used when nesting."""

    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "full_name", "email"]
        read_only_fields = fields

    def get_full_name(self, obj):
        return obj.full_name


class UserSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "first_name", "last_name", "full_name", "email", "phone", "created_at"]
        read_only_fields = ["id", "created_at"]
        # Uniqueness is checked in validate() so duplicates return 409, not 400.
        extra_kwargs = {"email": {"validators": []}, "phone": {"validators": []}}

    def get_full_name(self, obj):
        return obj.full_name

    def validate_first_name(self, value):
        return self._clean_name(value, "First name")

    def validate_last_name(self, value):
        return self._clean_name(value, "Last name")

    @staticmethod
    def _clean_name(value, label):
        value = value.strip()
        if not value:
            raise serializers.ValidationError(f"{label} cannot be blank.")
        if any(ch.isdigit() for ch in value):
            raise serializers.ValidationError(f"{label} cannot contain digits.")
        return value

    def validate_email(self, value):
        value = value.strip().lower()
        try:
            validate_email(value)
        except DjangoValidationError:
            raise serializers.ValidationError(f"'{value}' is not a valid email address.")
        return value

    def validate_phone(self, value):
        normalised = re.sub(r"[\s\-()]", "", value)
        if not PHONE_RE.match(normalised):
            raise serializers.ValidationError(
                "Phone must contain 7 to 14 digits, optionally prefixed with '+'."
            )
        return normalised

    def validate(self, attrs):
        others = User.objects.all()
        if self.instance is not None:
            others = others.exclude(pk=self.instance.pk)
        if "email" in attrs and others.filter(email__iexact=attrs["email"]).exists():
            raise Conflict(f"A user with email '{attrs['email']}' already exists.")
        if "phone" in attrs and others.filter(phone=attrs["phone"]).exists():
            raise Conflict(f"A user with phone '{attrs['phone']}' already exists.")
        return attrs


# --------------------------------------------------------------------------- #
# Workspaces & members
# --------------------------------------------------------------------------- #


class WorkspaceSerializer(serializers.ModelSerializer):
    owner = related_field(User.objects.all(), "User", write_only=True)
    owner_detail = UserSummarySerializer(source="owner", read_only=True)
    # Populated by .annotate(Count(...)) in WorkspaceViewSet.get_queryset().
    member_count = serializers.IntegerField(read_only=True)
    document_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Workspace
        fields = [
            "id", "name", "owner", "owner_detail", "is_active",
            "member_count", "document_count", "created_at",
        ]
        read_only_fields = ["id", "created_at"]

    def validate_name(self, value):
        value = value.strip()
        if len(value) < 2:
            raise serializers.ValidationError("Workspace name must be at least 2 characters long.")
        return value

    def validate_owner(self, value):
        if self.instance is not None and value != self.instance.owner:
            raise serializers.ValidationError("The owner of an existing workspace cannot be changed.")
        return value


class WorkspaceMemberSerializer(serializers.ModelSerializer):
    user = UserSummarySerializer(read_only=True)

    class Meta:
        model = WorkspaceMember
        fields = ["id", "user", "role", "joined_at"]
        read_only_fields = fields


class AddMemberSerializer(serializers.Serializer):
    user = related_field(User.objects.all(), "User")
    role = serializers.ChoiceField(
        choices=WorkspaceMember.Role.choices,
        default=WorkspaceMember.Role.VIEWER,
        error_messages={"invalid_choice": "'{input}' is not a valid role. Choose admin, editor or viewer."},
    )

    def validate(self, attrs):
        workspace = self.context["workspace"]
        if not workspace.is_active:
            raise serializers.ValidationError("Cannot add members to an inactive workspace.")
        # Duplicate membership is deliberately NOT pre-checked: the database's
        # UniqueConstraint raises IntegrityError, which the view turns into a 409.
        return attrs


# --------------------------------------------------------------------------- #
# Tags
# --------------------------------------------------------------------------- #


def normalise_tag_name(value):
    value = " ".join(value.split()).lower()
    if not value:
        raise serializers.ValidationError("Tag name cannot be blank.")
    return value


class TagSerializer(serializers.ModelSerializer):
    document_count = serializers.SerializerMethodField()

    class Meta:
        model = Tag
        fields = ["id", "name", "document_count"]
        read_only_fields = ["id"]
        # Let the database UniqueConstraint decide; the view maps IntegrityError to 409.
        extra_kwargs = {"name": {"validators": []}}

    def get_document_count(self, obj):
        annotated = getattr(obj, "document_count", None)
        return annotated if annotated is not None else obj.documents.count()

    def validate_name(self, value):
        return normalise_tag_name(value)


class TagNameSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ["id", "name"]
        read_only_fields = fields


class AddTagsSerializer(serializers.Serializer):
    tag_ids = serializers.ListField(child=serializers.UUIDField(), required=False, default=list)
    names = serializers.ListField(
        child=serializers.CharField(max_length=100), required=False, default=list
    )

    def validate_names(self, value):
        return sorted({normalise_tag_name(name) for name in value})

    def validate(self, attrs):
        if not attrs["tag_ids"] and not attrs["names"]:
            raise serializers.ValidationError("Provide at least one tag in 'tag_ids' or 'names'.")
        requested = set(attrs["tag_ids"])
        found = set(Tag.objects.filter(id__in=requested).values_list("id", flat=True))
        missing = requested - found
        if missing:
            raise serializers.ValidationError(
                {"tag_ids": [f"Tag with id '{tag_id}' does not exist." for tag_id in sorted(map(str, missing))]}
            )
        return attrs


# --------------------------------------------------------------------------- #
# Documents & versions
# --------------------------------------------------------------------------- #


class DocumentSerializer(serializers.ModelSerializer):
    """Read representation + create."""

    workspace = related_field(Workspace.objects.all(), "Workspace")
    workspace_name = serializers.CharField(source="workspace.name", read_only=True)
    created_by = related_field(User.objects.all(), "User", write_only=True)
    created_by_detail = UserSummarySerializer(source="created_by", read_only=True)
    tags = TagNameSerializer(many=True, read_only=True)
    # Populated by .annotate(Count(...)) in DocumentViewSet.get_queryset().
    version_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Document
        fields = [
            "id", "title", "content", "status", "workspace", "workspace_name",
            "created_by", "created_by_detail", "tags", "version_count", "updated_at",
        ]
        read_only_fields = ["id", "updated_at"]

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Title cannot be blank.")
        return value

    def validate(self, attrs):
        workspace, user = attrs["workspace"], attrs["created_by"]
        if not workspace.is_active:
            raise serializers.ValidationError({"workspace": ["Cannot create documents in an inactive workspace."]})
        role = member_role(workspace, user)
        if role is None:
            raise PermissionDenied(f"User '{user.pk}' is not a member of workspace '{workspace.pk}'.")
        if role not in WorkspaceMember.WRITE_ROLES:
            raise PermissionDenied("Viewers cannot create documents; an admin or editor role is required.")
        return attrs


class DocumentUpdateSerializer(serializers.ModelSerializer):
    """PUT/PATCH: edit title/content/status. Every save produces a new version."""

    saved_by = related_field(User.objects.all(), "User", write_only=True)

    class Meta:
        model = Document
        fields = ["title", "content", "status", "saved_by"]
        extra_kwargs = {"content": {"required": True}, "status": {"required": False}}

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Title cannot be blank.")
        return value

    def validate(self, attrs):
        document = self.instance
        user = attrs["saved_by"] if "saved_by" in attrs else None
        if user is None:
            raise serializers.ValidationError({"saved_by": ["This field is required."]})
        role = member_role(document.workspace, user)
        if role is None:
            raise PermissionDenied(f"User '{user.pk}' is not a member of this document's workspace.")
        if role not in WorkspaceMember.WRITE_ROLES:
            raise PermissionDenied("Viewers cannot edit documents; an admin or editor role is required.")
        new_status = attrs.get("status", document.status)
        if document.status == Document.Status.ARCHIVED and new_status == Document.Status.ARCHIVED:
            raise serializers.ValidationError(
                "Archived documents are read-only. Set status to 'draft' or 'published' to edit."
            )
        return attrs

    def update(self, instance, validated_data):
        # Record who made the change, for the version row and the audit-log signal.
        instance._actor = validated_data.pop("saved_by")
        return super().update(instance, validated_data)


class DocumentVersionSerializer(serializers.ModelSerializer):
    saved_by = UserSummarySerializer(read_only=True)

    class Meta:
        model = DocumentVersion
        fields = ["id", "version_number", "content", "saved_by", "saved_at"]
        read_only_fields = fields


# --------------------------------------------------------------------------- #
# Comments
# --------------------------------------------------------------------------- #


class CommentSerializer(serializers.ModelSerializer):
    document = related_field(Document.objects.select_related("workspace"), "Document")
    author = related_field(User.objects.all(), "User", write_only=True)
    author_detail = UserSummarySerializer(source="author", read_only=True)
    parent = related_field(Comment.objects.all(), "Comment", required=False, allow_null=True)
    is_reply = serializers.SerializerMethodField()
    replies = serializers.SerializerMethodField()

    class Meta:
        model = Comment
        fields = [
            "id", "document", "author", "author_detail", "content",
            "parent", "is_reply", "replies", "created_at",
        ]
        read_only_fields = ["id", "created_at"]

    def get_is_reply(self, obj):
        return obj.parent_id is not None

    def get_replies(self, obj):
        # The list view pre-builds {parent_id: [children]} from ONE query, so the
        # recursion below does not hit the database per comment.
        children_map = self.context.get("children_map")
        if children_map is not None:
            children = children_map.get(obj.id, [])
        else:
            children = obj.replies.select_related("author").order_by("created_at")
        return CommentSerializer(children, many=True, context=self.context).data

    def validate_content(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Comment content cannot be blank.")
        return value

    def validate(self, attrs):
        document, author, parent = attrs["document"], attrs["author"], attrs.get("parent")
        if parent is not None and parent.document_id != document.id:
            raise serializers.ValidationError(
                {"parent": ["The parent comment belongs to a different document."]}
            )
        if member_role(document.workspace, author) is None:
            raise PermissionDenied("Only members of the document's workspace can comment on it.")
        return attrs


# --------------------------------------------------------------------------- #
# Audit logs
# --------------------------------------------------------------------------- #


class AuditLogSerializer(serializers.ModelSerializer):
    actor = UserSummarySerializer(read_only=True)

    class Meta:
        model = AuditLog
        fields = ["id", "actor", "action", "model_name", "object_id", "timestamp"]
        read_only_fields = fields
