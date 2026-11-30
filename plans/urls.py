from django.urls import path

from . import views

app_name = 'plans'

urlpatterns = [
    path('cliente/<uuid:client_pk>/nuevo/', views.plan_create, name='create'),
    path('<uuid:pk>/editar/', views.plan_edit, name='edit'),
    path('<uuid:pk>/archivar/', views.plan_archive, name='archive'),
    path('<uuid:pk>/borrar/', views.plan_delete, name='delete'),
    path('productos/', views.product_list, name='products'),
    path('productos/nuevo/', views.product_create, name='product_create'),
    path('productos/<uuid:pk>/', views.product_edit, name='product_edit'),
    path('productos/<uuid:pk>/quitar/', views.product_remove, name='product_remove'),
    path('productos/<uuid:pk>/recuperar/', views.product_restore, name='product_restore'),
    path('archivo/<str:token>/', views.plan_file, name='file'),
    path('<uuid:pk>/descargar/', views.plan_download, name='download'),
]
