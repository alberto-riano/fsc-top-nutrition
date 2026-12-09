from django.conf import settings
from django.urls import path, reverse_lazy
from django.contrib.auth import views as auth_views
from . import views

app_name = 'accounts'

urlpatterns = [
    path('login/', auth_views.LoginView.as_view(
        template_name='accounts/login.html',
        redirect_authenticated_user=True,
    ), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('perfil/', views.profile, name='profile'),
    path('foto/<uuid:pk>/', views.avatar, name='avatar'),
    path('consentimiento/', views.health_consent, name='consent'),
    path('bienvenida/', views.welcome, name='welcome'),
    path('perfil/contrasena/', views.password_change, name='password_change'),

    # Invitación: el cliente establece su contraseña desde el enlace del entrenador.
    path('invitacion/<uidb64>/<token>/', views.accept_invite, name='accept_invite'),

    # Recuperación de contraseña (flujo nativo de Django con plantillas propias)
    path('password-reset/', auth_views.PasswordResetView.as_view(
        template_name='accounts/password_reset_form.html',
        email_template_name='accounts/password_reset_email.txt',
        subject_template_name='accounts/password_reset_subject.txt',
        extra_email_context={'site_name': settings.SITE_NAME},
        success_url=reverse_lazy('accounts:password_reset_done'),
    ), name='password_reset'),
    path('password-reset/done/', auth_views.PasswordResetDoneView.as_view(
        template_name='accounts/password_reset_done.html',
    ), name='password_reset_done'),
    path('password-reset/confirm/<uidb64>/<token>/', auth_views.PasswordResetConfirmView.as_view(
        template_name='accounts/password_reset_confirm.html',
        success_url=reverse_lazy('accounts:password_reset_complete'),
    ), name='password_reset_confirm'),
    path('password-reset/complete/', auth_views.PasswordResetCompleteView.as_view(
        template_name='accounts/password_reset_complete.html',
    ), name='password_reset_complete'),
]
