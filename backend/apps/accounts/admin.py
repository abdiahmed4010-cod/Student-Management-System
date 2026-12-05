"""
Django Admin registration for STUDENTLY's custom User model (Stage 3.3).

Respects the Phase 2 architecture (AbstractBaseUser without PermissionsMixin):
- Does not reference `groups` or `user_permissions`.
- Uses Django's password hashing and validation on user creation and updates.
- Does not bypass the custom fail-closed RBAC permission methods.
"""

from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import ReadOnlyPasswordHashField
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied

from apps.accounts.models import User, UserPermission
from apps.accounts.rbac import validate_teacher_ceiling
from config.admin_security import RBACInlineMixin, RBACModelAdminMixin


class UserPermissionInline(RBACInlineMixin, admin.TabularInline):
    model = UserPermission
    rbac_module = "users"
    allow_delete = False
    can_delete = False
    extra = 0
    fields = (
        "module",
        "can_view",
        "can_add",
        "can_edit",
        "can_delete",
        "can_import",
        "can_print",
        "can_export",
    )

    def _can_edit_target_permissions(self, request, obj=None) -> bool:
        if not self._check_rbac(request, "edit"):
            return False
        user = request.user
        if user.is_superuser and user.role == "ADMIN":
            return True
        if obj is not None:
            if obj.is_superuser:
                return False
            if obj.pk == user.pk:
                return False
        return True

    def has_add_permission(self, request, obj=None):
        return self._can_edit_target_permissions(request, obj)

    def has_change_permission(self, request, obj=None):
        return self._can_edit_target_permissions(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False


class CustomUserCreationForm(forms.ModelForm):
    password = forms.CharField(
        label="Password",
        widget=forms.PasswordInput,
        help_text="Enter a strong password matching Django password validators.",
    )
    password_confirm = forms.CharField(
        label="Password confirmation",
        widget=forms.PasswordInput,
    )

    class Meta:
        model = User
        fields = ("email", "full_name", "role", "teacher", "status", "is_active", "is_staff", "is_superuser")

    def clean_password_confirm(self):
        password = self.cleaned_data.get("password")
        password_confirm = self.cleaned_data.get("password_confirm")
        if password and password_confirm and password != password_confirm:
            raise forms.ValidationError("Passwords do not match.")
        if password:
            validate_password(password, user=self.instance)
        return password_confirm

    def clean(self):
        cleaned_data = super().clean()
        role = cleaned_data.get("role")
        is_superuser = cleaned_data.get("is_superuser")
        status = cleaned_data.get("status")
        is_active = cleaned_data.get("is_active")

        if is_superuser and role != "ADMIN":
            self.add_error(
                "is_superuser",
                "TEACHER accounts cannot be created with superuser privileges. "
                "Only ADMIN accounts may hold superuser status.",
            )
        if status == "Deactivated" and is_active:
            self.add_error(
                "is_active",
                "A deactivated user cannot have is_active=True.",
            )
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
        return user


class CustomUserChangeForm(forms.ModelForm):
    password = ReadOnlyPasswordHashField(
        label="Password",
        help_text=(
            "Raw passwords are not stored. Use the password change form "
            "to update this user's password."
        ),
    )

    class Meta:
        model = User
        fields = (
            "email",
            "password",
            "full_name",
            "role",
            "teacher",
            "status",
            "is_active",
            "is_staff",
            "is_superuser",
        )

    def clean(self):
        cleaned_data = super().clean()
        role = cleaned_data.get("role")
        is_superuser = cleaned_data.get("is_superuser")
        status = cleaned_data.get("status")
        is_active = cleaned_data.get("is_active")

        if is_superuser and role != "ADMIN":
            self.add_error(
                "is_superuser",
                "TEACHER accounts cannot be promoted to or retain superuser privileges. "
                "Only ADMIN accounts may hold superuser status.",
            )
        if status == "Deactivated" and is_active:
            self.add_error(
                "is_active",
                "A deactivated user cannot have is_active=True.",
            )
        return cleaned_data


@admin.register(User)
class CustomUserAdmin(RBACModelAdminMixin, BaseUserAdmin):
    rbac_module = "users"
    allow_delete = True

    form = CustomUserChangeForm
    add_form = CustomUserCreationForm

    list_display = ("email", "full_name", "role", "status", "is_active", "is_staff", "is_superuser")
    list_filter = ("role", "status", "is_active", "is_staff", "is_superuser")
    search_fields = ("email", "full_name")
    ordering = ("full_name",)
    filter_horizontal = ()
    readonly_fields = ("id", "last_login", "created_at", "updated_at")
    inlines = [UserPermissionInline]

    fieldsets = (
        (None, {"fields": ("id", "email", "password")}),
        ("Profile", {"fields": ("full_name", "role", "teacher", "status")}),
        ("Access Flags", {"fields": ("is_active", "is_staff", "is_superuser")}),
        ("Timestamps", {"fields": ("last_login", "created_at", "updated_at")}),
    )

    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "email",
                    "full_name",
                    "role",
                    "teacher",
                    "status",
                    "password",
                    "password_confirm",
                    "is_active",
                    "is_staff",
                    "is_superuser",
                ),
            },
        ),
    )

    def get_readonly_fields(self, request, obj=None):
        ro = list(super().get_readonly_fields(request, obj))
        if not (request.user.is_superuser and request.user.role == "ADMIN"):
            for flag in ("is_staff", "is_superuser"):
                if flag not in ro:
                    ro.append(flag)
        return tuple(ro)

    def has_change_permission(self, request, obj=None):
        if not super().has_change_permission(request, obj):
            return False
        if obj is not None and obj.is_superuser and not (request.user.is_superuser and request.user.role == "ADMIN"):
            return False
        return True

    def has_delete_permission(self, request, obj=None):
        if not super().has_delete_permission(request, obj):
            return False
        if obj is not None:
            if obj.pk == request.user.pk:
                return False
            if obj.is_superuser and not (request.user.is_superuser and request.user.role == "ADMIN"):
                return False
        return True

    def save_model(self, request, obj, form, change):
        if not (request.user.is_superuser and request.user.role == "ADMIN"):
            if obj.is_superuser or obj.is_staff:
                if not change:
                    raise PermissionDenied("Only ADMIN superusers may grant Django staff or superuser privileges.")
                prev = User.objects.filter(pk=obj.pk).only("is_staff", "is_superuser").first()
                if prev and (obj.is_superuser != prev.is_superuser or obj.is_staff != prev.is_staff):
                    raise PermissionDenied("Only ADMIN superusers may modify Django staff or superuser privileges.")
        super().save_model(request, obj, form, change)

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for inst in instances:
            if isinstance(inst, UserPermission):
                flags = {
                    "can_view": inst.can_view,
                    "can_add": inst.can_add,
                    "can_edit": inst.can_edit,
                    "can_delete": inst.can_delete,
                    "can_import": inst.can_import,
                    "can_print": inst.can_print,
                    "can_export": inst.can_export,
                }
                if inst.user.role == "TEACHER":
                    validate_teacher_ceiling(inst.module, flags)
                if not (request.user.is_superuser and request.user.role == "ADMIN"):
                    if inst.user.is_superuser:
                        raise PermissionDenied("Only ADMIN superusers may modify superuser permissions.")
                    if inst.user_id == request.user.pk:
                        raise PermissionDenied("Non-superusers cannot modify their own permissions.")
                    for flag, enabled in flags.items():
                        if enabled and not request.user.has_perm(f"{inst.module}.{flag}"):
                            raise PermissionDenied(f"Cannot grant '{inst.module}.{flag}' without possessing it.")
            inst.save()
        for obj in formset.deleted_objects:
            if isinstance(obj, UserPermission) and obj.user.is_superuser and not (
                request.user.is_superuser and request.user.role == "ADMIN"
            ):
                raise PermissionDenied("Only ADMIN superusers may delete superuser permissions.")
            obj.delete()
        formset.save_m2m()


@admin.register(UserPermission)
class UserPermissionAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "users"
    allow_delete = False

    list_display = (
        "user",
        "module",
        "can_view",
        "can_add",
        "can_edit",
        "can_delete",
        "can_import",
        "can_print",
        "can_export",
    )
    list_filter = ("module", "can_view", "can_add", "can_edit", "can_delete")
    search_fields = ("user__email", "user__full_name", "module")
    ordering = ("user__email", "module")

    def has_change_permission(self, request, obj=None):
        if not super().has_change_permission(request, obj):
            return False
        if obj is not None and obj.user.is_superuser and not (request.user.is_superuser and request.user.role == "ADMIN"):
            return False
        return True

    def save_model(self, request, obj, form, change):
        flags = {
            "can_view": obj.can_view,
            "can_add": obj.can_add,
            "can_edit": obj.can_edit,
            "can_delete": obj.can_delete,
            "can_import": obj.can_import,
            "can_print": obj.can_print,
            "can_export": obj.can_export,
        }
        if obj.user.role == "TEACHER":
            validate_teacher_ceiling(obj.module, flags)
        if not (request.user.is_superuser and request.user.role == "ADMIN"):
            if obj.user.is_superuser:
                raise PermissionDenied("Only ADMIN superusers may modify superuser permissions.")
            if obj.user_id == request.user.pk:
                raise PermissionDenied("Non-superusers cannot modify their own permissions.")
            for flag, enabled in flags.items():
                if enabled and not request.user.has_perm(f"{obj.module}.{flag}"):
                    raise PermissionDenied(f"Cannot grant '{obj.module}.{flag}' without possessing it.")
        super().save_model(request, obj, form, change)

