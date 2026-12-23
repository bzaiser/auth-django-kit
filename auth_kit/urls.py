from django.urls import path

from . import views

app_name = "auth_kit"

urlpatterns = [
    path("login/", views.StudioLoginView.as_view(), name="login"),
    path("register/", views.register_view, name="register"),
    path("logout/", views.StudioLogoutView.as_view(), name="logout"),
    path("profile/", views.profile_view, name="profile"),
    path("profile/privacy/", views.privacy_save_view, name="privacy_save"),
    path("profile/privacy/export/", views.export_my_data_view, name="export_my_data"),
    path("profile/privacy/delete-request/", views.request_deletion_view, name="request_deletion"),
    path("profile/token/", views.regenerate_token_view, name="regenerate_token"),
    path("newsletter/unsubscribe/<str:token>/", views.newsletter_unsubscribe_view, name="newsletter_unsubscribe"),
    path("password/", views.StudioPasswordChangeView.as_view(), name="password_change"),
]
