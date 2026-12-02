from django.contrib.auth.views import LogoutView
from django.urls import path

from accounts import views
from accounts.forms import EmailAuthenticationForm
from accounts.models import CompanyStatus

urlpatterns = [
    path("regisztracio/", views.register, name="register"),
    path("regisztracio/elkuldve/", views.verification_sent, name="verification_sent"),
    path("regisztracio/ceg/", views.register, {"company": True}, name="register_company"),
    path("regisztracio/ceg/elkuldve/", views.verification_sent, {"company": True}, name="company_verification_sent"),
    path("ceg/mestermeghivok/", views.company_invitation_list, name="company_invitation_list"),
    path(
        "ceg/mestermeghivok/<int:invitation_id>/visszavonas/",
        views.company_invitation_revoke, name="company_invitation_revoke",
    ),
    path("mestermeghivo/<str:token>/", views.company_invitation_detail, name="company_invitation_detail"),
    path("mestermeghivo/<str:token>/elfogadas/", views.company_invitation_accept, name="company_invitation_accept"),
    path("ugyfelszolgalat/cegregisztraciok/", views.company_review_list, name="company_review_list"),
    path(
        "ugyfelszolgalat/cegregisztraciok/<int:company_id>/jovahagyas/",
        views.review_company, {"decision": CompanyStatus.APPROVED}, name="company_approve",
    ),
    path(
        "ugyfelszolgalat/cegregisztraciok/<int:company_id>/elutasitas/",
        views.review_company, {"decision": CompanyStatus.REJECTED}, name="company_reject",
    ),
    # Belépve a LOGIN_REDIRECT_URL-re (főoldal) irányít. Nincs hurok: rossz szerepkörnél 403 jön, nem belépés.
    path(
        "belepes/",
        views.AccountLoginView.as_view(redirect_authenticated_user=True, authentication_form=EmailAuthenticationForm),
        name="login",
    ),
    path("kilepes/", LogoutView.as_view(), name="logout"),
    # The fixed paths come before <token>, which would also match "ujrakuldes".
    path("email-megerosites/ujrakuldes/", views.resend_verification, name="resend_verification"),
    path("email-megerosites/ujrakuldes/elkuldve/", views.resend_verification_sent, name="resend_verification_sent"),
    path("email-megerosites/<str:token>/", views.verify_email, name="verify_email"),
    path("jelszo-visszaallitas/", views.password_reset, name="password_reset"),
    path("jelszo-visszaallitas/elkuldve/", views.password_reset_sent, name="password_reset_sent"),
    # The e-mailed link; the view redirects it to "<uidb64>/uj-jelszo/", without the token.
    path(
        "jelszo-visszaallitas/<uidb64>/<token>/", views.PasswordResetConfirm.as_view(),
        name="password_reset_confirm",
    ),
]
