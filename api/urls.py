from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from . import center, records, views

app_name = 'api'

urlpatterns = [
    path('auth/login/', views.LoginView.as_view(), name='login'),
    path('auth/refresh/', TokenRefreshView.as_view(), name='token_refresh'),

    path('me/', views.MeView.as_view(), name='me'),
    path('me/profile/', views.MyClientProfileView.as_view(), name='my-profile'),
    path('me/consent/', views.ConsentView.as_view(), name='consent'),
    path('me/password/', views.PasswordView.as_view(), name='password'),
    path('me/password/warned/', views.WeakPasswordWarnedView.as_view(), name='password-warned'),
    path('me/questionnaire/', views.MyQuestionnaireView.as_view(), name='my-questionnaire'),
    path('me/delete/', views.AccountDeleteView.as_view(), name='account-delete'),

    path('bonos/', views.BonoListView.as_view(), name='bonos'),
    path('metrics/body/', views.BodyMeasurementListView.as_view(), name='body-measurements'),
    path('metrics/body/read-report/', views.MyBodyReportReadView.as_view(), name='my-body-read-report'),
    path('metrics/body/upload-link/', views.MyBodyReportUploadLinkView.as_view(), name='my-body-upload-link'),
    path('metrics/circumference/', views.CircumferenceListView.as_view(), name='circumference'),
    path('metrics/strength/', views.StrengthPRListView.as_view(), name='strength-prs'),
    path('metrics/endurance/', views.EnduranceTestListView.as_view(), name='endurance-tests'),
    path('plans/', views.PlanListView.as_view(), name='plans'),

    path('devices/register/', views.DeviceTokenRegisterView.as_view(), name='device-register'),

    # Entrenador
    path('trainer/clients/', views.TrainerClientListView.as_view(), name='trainer-clients'),
    path('trainer/clients/<uuid:client_pk>/', views.TrainerClientDetailView.as_view(), name='trainer-client-detail'),
    path('trainer/clients/<uuid:client_pk>/invite/', views.TrainerClientInviteView.as_view(), name='trainer-client-invite'),
    path('trainer/usernames/check/', views.TrainerUsernameCheckView.as_view(), name='trainer-username-check'),
    path('trainer/calendar/', views.TrainerCalendarView.as_view(), name='trainer-calendar'),
    path('trainer/planned/', views.TrainerPlannedSessionsView.as_view(), name='trainer-planned'),
    path('trainer/planned/<uuid:pk>/', views.TrainerPlannedSessionView.as_view(), name='trainer-planned-detail'),
    path('trainer/planned/<uuid:pk>/done/', views.TrainerPlannedDoneView.as_view(), name='trainer-planned-done'),
    path('trainer/google-calendar/', views.TrainerGoogleCalendarView.as_view(), name='trainer-google-calendar'),
    path('trainer/test-types/', views.TrainerTestTypesView.as_view(), name='trainer-test-types'),
    path('trainer/test-types/<uuid:pk>/', views.TrainerTestTypeView.as_view(), name='trainer-test-type'),
    path('trainer/catalog/', views.TrainerCatalogView.as_view(), name='trainer-catalog'),
    path('trainer/clients/<uuid:client_pk>/bonos/', views.TrainerBonoListView.as_view(), name='trainer-bonos'),
    path('trainer/clients/<uuid:client_pk>/sessions/mark/', views.TrainerMarkSessionView.as_view(), name='trainer-mark-session'),
    path('trainer/clients/<uuid:client_pk>/metrics/body/', views.TrainerBodyMeasurementListView.as_view(), name='trainer-body-measurements'),
    path('trainer/clients/<uuid:client_pk>/metrics/body/read-report/', views.TrainerBodyReportReadView.as_view(), name='trainer-body-read-report'),
    path('trainer/clients/<uuid:client_pk>/metrics/body/upload-link/', views.TrainerBodyReportUploadLinkView.as_view(), name='trainer-body-upload-link'),
    path('trainer/clients/<uuid:client_pk>/metrics/circumference/', views.TrainerCircumferenceListCreateView.as_view(), name='trainer-circumference'),
    path('trainer/clients/<uuid:client_pk>/metrics/strength/', views.TrainerStrengthPRListView.as_view(), name='trainer-strength-prs'),
    path('trainer/clients/<uuid:client_pk>/metrics/endurance/', views.TrainerEnduranceTestListView.as_view(), name='trainer-endurance-tests'),
    path('trainer/products/', views.TrainerProductListCreateView.as_view(), name='trainer-products'),
    path('trainer/products/<uuid:pk>/', views.TrainerProductDetailView.as_view(), name='trainer-product-detail'),
    path('trainer/clients/<uuid:client_pk>/plans/', views.TrainerPlanListCreateView.as_view(), name='trainer-plans'),

    # Corregir lo apuntado
    path('trainer/sessions/', records.GroupSessionView.as_view(), name='trainer-sessions'),
    path('trainer/sessions/undo/', records.UndoSessionsView.as_view(), name='trainer-sessions-undo'),
    path('trainer/sessions/<uuid:pk>/', records.SessionView.as_view(), name='trainer-session'),
    path('trainer/bonos/<uuid:pk>/', records.BonoView.as_view(), name='trainer-bono'),
    path('trainer/plans/<uuid:pk>/', records.PlanView.as_view(), name='trainer-plan'),
    path('trainer/metrics/body/<uuid:pk>/', records.BodyView.as_view(), name='trainer-body'),
    path('trainer/metrics/circumference/<uuid:pk>/', records.CircumferenceView.as_view(), name='trainer-circ'),
    path('trainer/metrics/strength/<uuid:pk>/', records.StrengthView.as_view(), name='trainer-strength'),
    path('trainer/metrics/endurance/<uuid:pk>/', records.EnduranceView.as_view(), name='trainer-endurance'),

    # El centro
    path('trainer/today/', center.TodayView.as_view(), name='trainer-today'),
    path('trainer/center/', center.CenterSummaryView.as_view(), name='trainer-center'),
    path('trainer/team/', center.TeamView.as_view(), name='trainer-team'),
    path('trainer/team/<uuid:pk>/', center.TeamMemberView.as_view(), name='trainer-team-member'),
    path('trainer/team/<uuid:pk>/invite/', center.TeamInviteView.as_view(), name='trainer-team-invite'),
]
