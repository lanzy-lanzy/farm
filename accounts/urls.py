from django.urls import path
from django.views.generic import RedirectView

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.CustomLoginView.as_view(), name="login"),
    path("logout/", views.CustomLogoutView.as_view(), name="logout"),
    path("register/", views.register, name="register"),
    path("register/buyer/", views.register, {"default_role": "buyer"}, name="register_buyer"),
    path("register/supplier/", views.register, {"default_role": "supplier"}, name="register_supplier"),
    path("profile/", views.profile, name="profile"),
    path("users/", views.user_list, name="user_list"),
    path("users/create/", views.user_create, name="user_create"),
    path("users/<int:pk>/", views.user_detail, name="user_detail"),
    path("users/<int:pk>/edit/", views.user_update, name="user_update"),
    path("users/<int:pk>/delete/", views.user_delete, name="user_delete"),
    path("users/<int:pk>/reset-portal-password/", views.reset_portal_password, name="reset_portal_password"),
    path("verify/queue/", views.verification_queue, name="verification_queue"),
    # Previously sent mobile registration notifications still link here.
    path("accounts/verifications/", RedirectView.as_view(pattern_name="accounts:verification_queue")),
    path("verify/<str:kind>/<int:pk>/", views.verification_action, name="verification_action"),
]
