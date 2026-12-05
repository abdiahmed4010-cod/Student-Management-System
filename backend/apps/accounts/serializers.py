"""
Authentication, User and RBAC Serializers for STUDENTLY (Stages 3.3 & 3.6).
"""

import logging

from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from rest_framework import exceptions, serializers
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.serializers import (
    TokenObtainPairSerializer,
    TokenRefreshSerializer,
)
from rest_framework_simplejwt.tokens import RefreshToken

from apps.academics.models import Teacher
from apps.accounts.models import (
    VALID_ACTION_FIELDS,
    VALID_MODULES,
    VALID_ROLES,
    User,
    UserPermission,
)
from apps.accounts.rbac import (
    get_user_effective_permissions,
    provision_user_permissions,
    validate_teacher_ceiling,
)

logger = logging.getLogger("studently.api")


def _validate_authenticated_user_profile(user, *, error_cls=exceptions.AuthenticationFailed, message="No active account found with the given credentials"):
    """
    Fail-closed account, role, and profile integrity validation for authentication & refresh.
    Never modifies database records, never assigns default ADMIN privileges, and logs only
    safe diagnostic metadata (no secrets/passwords/tokens).
    """
    if user is None:
        raise error_cls(message)

    if not getattr(user, "is_active", False) or getattr(user, "status", None) != "Active":
        logger.warning("Authentication rejected: inactive account user_id=%s", getattr(user, "id", "unknown"))
        raise error_cls(message)

    role = getattr(user, "role", None)
    if role not in VALID_ROLES:
        logger.warning("Authentication rejected: invalid or missing role for user_id=%s", getattr(user, "id", "unknown"))
        raise error_cls(message)

    if getattr(user, "is_superuser", False) and role != "ADMIN":
        logger.warning("Authentication rejected: inconsistent superuser flag for user_id=%s", getattr(user, "id", "unknown"))
        raise error_cls(message)

    if role == "ADMIN" and getattr(user, "teacher_id", None):
        logger.warning("Authentication rejected: invalid teacher linkage on ADMIN user_id=%s", getattr(user, "id", "unknown"))
        raise error_cls(message)

    if role == "TEACHER" and getattr(user, "teacher_id", None):
        teacher = getattr(user, "teacher", None)
        if not teacher or getattr(teacher, "account_status", None) != "Active":
            logger.warning("Authentication rejected: inactive or missing teacher profile for user_id=%s", getattr(user, "id", "unknown"))
            raise error_cls(message)


def _validate_teacher_assignment(teacher, role, instance=None):
    """Enforce 1-to-(0..1) Teacher-to-User uniqueness and TEACHER role requirement."""
    if teacher is None:
        return
    if role != "TEACHER":
        raise serializers.ValidationError(
            {"role": "Only TEACHER accounts can be linked to a Teacher profile."}
        )
    qs = User.objects.filter(teacher=teacher)
    if instance is not None:
        qs = qs.exclude(pk=instance.pk)
    if qs.exists():
        raise serializers.ValidationError(
            {"teacherId": "This teacher already has a linked user account."}
        )


class StudentlyTokenObtainPairSerializer(TokenObtainPairSerializer):
    """
    Issues JWT access & refresh tokens for active STUDENTLY accounts.
    - Normalizes email to lowercase prior to authentication.
    - Enforces active status, valid role, and profile integrity (fail closed; never defaults to ADMIN).
    - Never includes password hashes in token claims or API responses.
    """

    def validate(self, attrs):
        if self.username_field in attrs and isinstance(attrs[self.username_field], str):
            attrs[self.username_field] = attrs[self.username_field].strip().lower()

        data = super().validate(attrs)

        _validate_authenticated_user_profile(
            self.user,
            error_cls=exceptions.AuthenticationFailed,
            message=self.error_messages["no_active_account"],
        )

        data["user"] = UserSerializer(self.user).data
        return data


class StudentlyTokenRefreshSerializer(TokenRefreshSerializer):
    """
    Validates refresh tokens while re-verifying user active status, valid role, and profile integrity
    before issuing a fresh access token or rotating refresh credentials.
    """

    def validate(self, attrs):
        raw_refresh = attrs.get("refresh")
        try:
            token = RefreshToken(raw_refresh)
            user_id = token.get("user_id")
        except Exception as exc:
            raise InvalidToken("Token is invalid or expired.") from exc

        user = User.objects.select_related("teacher").filter(pk=user_id).first()
        _validate_authenticated_user_profile(
            user,
            error_cls=InvalidToken,
            message="Token is invalid or expired.",
        )

        return super().validate(attrs)


class UserPermissionSerializer(serializers.ModelSerializer):
    """Serializes granular UserPermission records."""

    class Meta:
        model = UserPermission
        fields = [
            "id",
            "module",
            "can_view",
            "can_add",
            "can_edit",
            "can_delete",
            "can_import",
            "can_print",
            "can_export",
        ]
        read_only_fields = ["id"]


class UserSerializer(serializers.ModelSerializer):
    """Serializes User accounts with frontend compatibility aliases."""

    effective_permissions = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "full_name",
            "role",
            "status",
            "is_active",
            "is_staff",
            "is_superuser",
            "teacher",
            "created_at",
            "updated_at",
            "effective_permissions",
        ]
        read_only_fields = ["id", "created_at", "updated_at", "is_staff", "effective_permissions"]

    def get_effective_permissions(self, obj):
        return get_user_effective_permissions(obj)

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        ret["fullName"] = ret.get("full_name")
        ret["teacherId"] = str(instance.teacher_id) if instance.teacher_id else None
        return ret


class UserCreateSerializer(serializers.ModelSerializer):
    """Creates a new User account with password validation and anti-escalation."""

    password = serializers.CharField(write_only=True, required=True, style={"input_type": "password"})
    full_name = serializers.CharField(required=False)
    fullName = serializers.CharField(required=False, write_only=True)
    teacher = serializers.PrimaryKeyRelatedField(queryset=Teacher.objects.all(), required=False, allow_null=True)
    teacherId = serializers.PrimaryKeyRelatedField(
        source="teacher", queryset=Teacher.objects.all(), required=False, allow_null=True, write_only=True
    )

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "full_name",
            "fullName",
            "password",
            "role",
            "status",
            "teacher",
            "teacherId",
            "is_superuser",
        ]
        read_only_fields = ["id"]

    def validate_password(self, value):
        try:
            validate_password(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(list(exc.messages))
        return value

    def validate(self, attrs):
        request = self.context.get("request")
        is_superuser = attrs.get("is_superuser", False)
        role = attrs.get("role", "TEACHER")

        # Resolve full_name from fullName if provided
        if not attrs.get("full_name"):
            full_name = self.initial_data.get("fullName") or self.initial_data.get("full_name")
            if full_name:
                attrs["full_name"] = str(full_name).strip()
            else:
                raise serializers.ValidationError({"full_name": "Full name is required."})

        # Anti-privilege escalation: only active superusers can create superusers
        if is_superuser:
            if not request or not request.user or not request.user.is_superuser:
                raise serializers.ValidationError(
                    {"is_superuser": "Only superusers can create superuser accounts."}
                )
            if role != "ADMIN":
                raise serializers.ValidationError(
                    {"is_superuser": "Only ADMIN role accounts can hold superuser privileges."}
                )

        _validate_teacher_assignment(attrs.get("teacher"), role)

        return attrs

    def create(self, validated_data):
        password = validated_data.pop("password")
        validated_data.pop("fullName", None)
        validated_data.pop("teacherId", None)
        if validated_data.get("status") == "Deactivated":
            validated_data["is_active"] = False
        with transaction.atomic():
            user = User(**validated_data)
            user.set_password(password)
            user.full_clean()
            user.save()
            if user.role == "TEACHER":
                provision_user_permissions(user, "teacher_default")
        return user


class UserUpdateSerializer(serializers.ModelSerializer):
    """Updates User account details."""

    full_name = serializers.CharField(required=False)
    fullName = serializers.CharField(required=False, write_only=True)
    teacher = serializers.PrimaryKeyRelatedField(queryset=Teacher.objects.all(), required=False, allow_null=True)
    teacherId = serializers.PrimaryKeyRelatedField(
        source="teacher", queryset=Teacher.objects.all(), required=False, allow_null=True, write_only=True
    )

    class Meta:
        model = User
        fields = [
            "email",
            "full_name",
            "fullName",
            "role",
            "status",
            "teacher",
            "teacherId",
            "is_active",
        ]

    def validate(self, attrs):
        request = self.context.get("request")
        instance = self.instance

        if not attrs.get("full_name") and self.initial_data.get("fullName"):
            attrs["full_name"] = str(self.initial_data.get("fullName")).strip()

        # Anti-privilege escalation: cannot modify superuser accounts unless superuser
        if instance and instance.is_superuser:
            if not request or not request.user or not request.user.is_superuser:
                raise exceptions.PermissionDenied(
                    "Non-superusers cannot modify superuser accounts."
                )

        # Non-superusers cannot change role to ADMIN if target is changing role
        new_role = attrs.get("role")
        if new_role and instance and new_role != instance.role:
            if not request or not request.user or not request.user.is_superuser:
                if request.user.role != "ADMIN" or not request.user.has_perm("users.can_edit"):
                    raise exceptions.PermissionDenied("Not authorized to change user roles.")

        effective_role = attrs.get("role", instance.role if instance else "TEACHER")
        effective_teacher = attrs["teacher"] if "teacher" in attrs else (instance.teacher if instance else None)
        _validate_teacher_assignment(effective_teacher, effective_role, instance=instance)

        return attrs

    def update(self, instance, validated_data):
        validated_data.pop("fullName", None)
        validated_data.pop("teacherId", None)
        if "status" in validated_data and "is_active" not in validated_data:
            validated_data["is_active"] = validated_data["status"] == "Active"
        return super().update(instance, validated_data)


class PasswordResetSerializer(serializers.Serializer):
    """Validates and applies password reset requests."""

    new_password = serializers.CharField(required=False, write_only=True)
    newPassword = serializers.CharField(required=False, write_only=True)

    def validate(self, attrs):
        pwd = attrs.get("new_password") or attrs.get("newPassword")
        if not pwd:
            raise serializers.ValidationError({"newPassword": "This field is required."})

        try:
            validate_password(pwd)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"newPassword": list(exc.messages)})

        attrs["resolved_password"] = pwd
        return attrs

    def update(self, instance, validated_data):
        validated_data.pop("fullName", None)
        validated_data.pop("teacherId", None)
        return super().update(instance, validated_data)


class ChangePasswordSerializer(serializers.Serializer):
    """Validates self-service password changes for authenticated users."""

    current_password = serializers.CharField(required=False, write_only=True)
    currentPassword = serializers.CharField(required=False, write_only=True)
    new_password = serializers.CharField(required=False, write_only=True)
    newPassword = serializers.CharField(required=False, write_only=True)
    confirm_password = serializers.CharField(required=False, write_only=True, allow_blank=True)
    confirmPassword = serializers.CharField(required=False, write_only=True, allow_blank=True)

    def validate(self, attrs):
        request = self.context.get("request")
        user = getattr(request, "user", None) if request else None
        if not user or not user.is_authenticated:
            raise exceptions.NotAuthenticated("Authentication credentials were not provided.")

        current_pwd = attrs.get("current_password")
        if current_pwd is None:
            current_pwd = attrs.get("currentPassword")

        new_pwd = attrs.get("new_password")
        if new_pwd is None:
            new_pwd = attrs.get("newPassword")

        confirm_pwd = attrs.get("confirm_password")
        if confirm_pwd is None:
            confirm_pwd = attrs.get("confirmPassword")

        if not current_pwd:
            raise serializers.ValidationError({"currentPassword": "Current password is required."})
        if not new_pwd:
            raise serializers.ValidationError({"newPassword": "New password is required."})

        if not user.check_password(current_pwd):
            raise serializers.ValidationError({"currentPassword": "Current password is incorrect."})

        if confirm_pwd is not None and confirm_pwd != new_pwd:
            raise serializers.ValidationError(
                {"confirmPassword": "New password and confirmation do not match."}
            )

        if current_pwd == new_pwd:
            raise serializers.ValidationError(
                {"newPassword": "New password must be different from the current password."}
            )

        try:
            validate_password(new_pwd, user=user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"newPassword": list(exc.messages)})

        attrs["resolved_password"] = new_pwd
        return attrs


class PermissionsUpdateSerializer(serializers.Serializer):
    """Validates and processes granular user permission updates."""

    permissions = serializers.DictField(child=serializers.DictField())

    def validate_permissions(self, value):
        for mod, flags in value.items():
            if mod not in VALID_MODULES:
                raise serializers.ValidationError(f"Invalid module identifier '{mod}'.")
            if not isinstance(flags, dict):
                raise serializers.ValidationError(f"Flags for '{mod}' must be an object.")
        return value


def is_user_eligible_for_password_reset(user) -> bool:
    """
    Fail-closed eligibility check for self-service email password recovery.
    Enforces active User status, valid role, superuser/teacher consistency,
    usable password, and active linked Teacher profile when applicable.
    """
    if user is None:
        return False
    if not getattr(user, "is_active", False) or getattr(user, "status", None) != "Active":
        return False
    role = getattr(user, "role", None)
    if role not in VALID_ROLES:
        return False
    if getattr(user, "is_superuser", False) and role != "ADMIN":
        return False
    if role == "ADMIN" and getattr(user, "teacher_id", None):
        return False
    if role == "TEACHER" and getattr(user, "teacher_id", None):
        teacher = getattr(user, "teacher", None)
        if not teacher or getattr(teacher, "account_status", None) != "Active":
            return False
    if not user.has_usable_password():
        return False
    return True


class PasswordResetRequestSerializer(serializers.Serializer):
    """Validates and normalizes email for self-service password reset requests."""

    email = serializers.EmailField(required=True, max_length=254)

    def validate_email(self, value):
        return str(value).strip().lower()


class PasswordResetConfirmSerializer(serializers.Serializer):
    """Validates uid, single-use reset token, and new password confirmation."""

    INVALID_LINK_MSG = (
        "This password reset link is invalid or has expired. "
        "Please request a new password reset."
    )

    uid = serializers.CharField(required=True, write_only=True)
    token = serializers.CharField(required=True, write_only=True)
    new_password = serializers.CharField(required=False, write_only=True)
    newPassword = serializers.CharField(required=False, write_only=True)
    confirm_password = serializers.CharField(required=False, write_only=True)
    confirmPassword = serializers.CharField(required=False, write_only=True)

    def validate(self, attrs):
        raw_uid = str(attrs.get("uid") or "").strip()
        raw_token = str(attrs.get("token") or "").strip()

        new_pwd = attrs.get("new_password")
        if new_pwd is None:
            new_pwd = attrs.get("newPassword")

        confirm_pwd = attrs.get("confirm_password")
        if confirm_pwd is None:
            confirm_pwd = attrs.get("confirmPassword")

        if not raw_uid or not raw_token:
            raise serializers.ValidationError({"detail": self.INVALID_LINK_MSG})
        if not new_pwd:
            raise serializers.ValidationError({"new_password": ["New password is required."]})
        if not confirm_pwd:
            raise serializers.ValidationError(
                {"confirm_password": ["Password confirmation is required."]}
            )
        if new_pwd != confirm_pwd:
            raise serializers.ValidationError(
                {"confirm_password": ["New password and confirmation do not match."]}
            )

        user = None
        try:
            decoded_pk = force_str(urlsafe_base64_decode(raw_uid))
            user = User.objects.select_related("teacher").filter(pk=decoded_pk).first()
        except (TypeError, ValueError, OverflowError, DjangoValidationError):
            user = None

        if not is_user_eligible_for_password_reset(user):
            raise serializers.ValidationError({"detail": self.INVALID_LINK_MSG})

        if not default_token_generator.check_token(user, raw_token):
            raise serializers.ValidationError({"detail": self.INVALID_LINK_MSG})

        try:
            validate_password(new_pwd, user=user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"new_password": list(exc.messages)})

        attrs["user"] = user
        attrs["token"] = raw_token
        attrs["resolved_password"] = new_pwd
        return attrs
