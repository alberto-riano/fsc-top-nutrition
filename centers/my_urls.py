from django.urls import path

from . import views

app_name = 'center'

urlpatterns = [
    path('', views.my_team, name='team'),
    path('personalizar/', views.my_customize, name='customize'),
    path('equipo/nuevo/', views.my_team_add, name='team_add'),
    path('equipo/<uuid:pk>/invitar/', views.my_team_invite, name='team_invite'),
    path('equipo/<uuid:pk>/admin/', views.my_team_admin, name='team_admin'),
    path('equipo/<uuid:pk>/permisos/', views.my_team_role, name='team_role'),
    path('equipo/<uuid:pk>/quitar/', views.my_team_revoke, name='team_revoke'),
]
