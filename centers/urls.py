from django.urls import path

from . import views

app_name = 'platform'

urlpatterns = [
    path('', views.center_list, name='centers'),
    path('centros/nuevo/', views.center_create, name='center_create'),
    path('centros/<uuid:pk>/', views.center_detail, name='center'),
    path('centros/<uuid:pk>/personalizar/', views.center_customize, name='customize'),
    path('centros/<uuid:pk>/equipo/nuevo/', views.trainer_create, name='trainer_create'),
    path('equipo/<uuid:pk>/invitar/', views.trainer_invite, name='trainer_invite'),
    path('equipo/<uuid:pk>/admin/', views.trainer_admin, name='trainer_admin'),
    path('equipo/<uuid:pk>/permisos/', views.trainer_role, name='trainer_role'),
    path('equipo/<uuid:pk>/quitar/', views.trainer_revoke, name='trainer_revoke'),
    path('colores/', views.theme_preview, name='theme'),
]
