from rest_framework import serializers

from accounts.models import User
from accounts.serializers import UserSummarySerializer

from .access import role_in
from .models import Workspace, WorkspaceMember


class WorkspaceSerializer(serializers.ModelSerializer):
    owner = UserSummarySerializer(read_only=True)
    member_count = serializers.IntegerField(read_only=True)
    document_count = serializers.IntegerField(read_only=True)
    my_role = serializers.SerializerMethodField()

    class Meta:
        model = Workspace
        fields = [
            "id", "name", "description", "owner", "is_active", "my_role",
            "member_count", "document_count", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "is_active", "created_at", "updated_at"]

    def get_my_role(self, workspace):
        # Annotated by the viewset; the fallback covers un-annotated instances.
        if hasattr(workspace, "my_role"):
            return workspace.my_role
        return role_in(self.context["request"].user, workspace.pk)

    def validate_name(self, value):
        value = value.strip()
        if len(value) < 3:
            raise serializers.ValidationError("Workspace name must be at least 3 characters.")
        return value


class WorkspaceMemberSerializer(serializers.ModelSerializer):
    user = UserSummarySerializer(read_only=True)
    user_id = serializers.PrimaryKeyRelatedField(
        source="user",
        queryset=User.objects.filter(is_active=True),
        write_only=True,
        error_messages={"does_not_exist": "No active user exists with this ID."},
    )
    role = serializers.ChoiceField(choices=WorkspaceMember.Role.choices)
    is_owner = serializers.SerializerMethodField()

    class Meta:
        model = WorkspaceMember
        fields = ["id", "user", "user_id", "role", "is_owner", "joined_at"]
        read_only_fields = ["id", "joined_at"]
        # No uniqueness validator on purpose: the database constraint is the
        # authority, and the resulting IntegrityError is reported as 409.
        validators = []

    def get_is_owner(self, member):
        return member.user_id == member.workspace.owner_id


class MemberRoleSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=WorkspaceMember.Role.choices)
