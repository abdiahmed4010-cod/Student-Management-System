"""
Authentication URL routes for STUDENTLY (Stage 3.3).
"""

from django.urls import path

from apps.accounts.views import (
    ChangePasswordView,
    CurrentUserView,
    LogoutView,
    PasswordResetConfirmView,
    PasswordResetRequestView,
    StudentlyTokenObtainPairView,
    StudentlyTokenRefreshView,
    StudentlyTokenVerifyView,
)

app_name = "accounts"

urlpatterns = [
    path("token/", StudentlyTokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("token/refresh/", StudentlyTokenRefreshView.as_view(), name="token_refresh"),
    path("token/verify/", StudentlyTokenVerifyView.as_view(), name="token_verify"),
    path("me/", CurrentUserView.as_view(), name="current_user"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("change-password/", ChangePasswordView.as_view(), name="change_password"),
    path("password-reset/", PasswordResetRequestView.as_view(), name="password_reset"),
    path("password-reset/confirm/", PasswordResetConfirmView.as_view(), name="password_reset_confirm"),
]
