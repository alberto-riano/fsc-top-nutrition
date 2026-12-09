from django.urls import path

from . import views

app_name = 'agenda'

urlpatterns = [
    path('nueva/', views.planned_create, name='create'),
    path('<uuid:pk>/', views.planned_edit, name='edit'),
    path('<uuid:pk>/cancelar/', views.planned_cancel, name='cancel'),
    path('<uuid:pk>/hecha/', views.planned_done, name='done'),
    path('google/conectar/', views.google_connect, name='google_connect'),
    path('google/callback/', views.google_callback, name='google_callback'),
    path('google/desconectar/', views.google_disconnect, name='google_disconnect'),
]
