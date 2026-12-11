from django.urls import path

from . import views

app_name = 'metrics'

urlpatterns = [
    path('cliente/<uuid:client_pk>/composicion/nueva/', views.body_create, name='body_create'),
    path('composicion/<uuid:pk>/borrar/', views.body_delete, name='body_delete'),
    path('cliente/<uuid:client_pk>/composicion/leer-informe/', views.body_read_report, name='body_read_report'),
    path('composicion/<uuid:pk>/informe/', views.body_report, name='body_report'),
    path('informe/<str:token>/', views.body_report_file, name='report_file'),
    path('subir-informe/<str:token>/', views.client_upload, name='client_upload'),
    path('subir-informe/<str:token>/leer/', views.client_upload_read, name='client_upload_read'),
    path('subir-informe/<str:token>/guardar/', views.client_upload_save, name='client_upload_save'),
    path('cliente/<uuid:client_pk>/fuerza/nueva/', views.pr_create, name='pr_create'),
    path('fuerza/<uuid:pk>/borrar/', views.pr_delete, name='pr_delete'),
    path('cliente/<uuid:client_pk>/test/nuevo/', views.test_create, name='test_create'),
    path('test/<uuid:pk>/borrar/', views.test_delete, name='test_delete'),
    path('pruebas/', views.test_type_list, name='test_types'),
    path('pruebas/nueva/', views.test_type_create, name='test_type_create'),
    path('pruebas/<uuid:pk>/', views.test_type_edit, name='test_type_edit'),
    path('pruebas/<uuid:pk>/borrar/', views.test_type_delete, name='test_type_delete'),
    path('cliente/<uuid:client_pk>/perimetros/nuevos/', views.circumference_create, name='circumference_create'),
    path('perimetros/<uuid:pk>/borrar/', views.circumference_delete, name='circumference_delete'),
]
