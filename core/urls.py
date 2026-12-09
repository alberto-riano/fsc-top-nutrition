"""
URL configuration para TraCoach.
"""
from django.conf import settings
from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView
from centers.views import app_download, center_logo
from .health import healthz

urlpatterns = [
    path('healthz/', healthz, name='healthz'),
    path('admin/', admin.site.urls),
    path('plataforma/', include('centers.urls')),
    path('centro/<slug:slug>/logo/', center_logo, name='center_logo'),
    path('centro/', include('centers.my_urls')),
    path('app/', app_download, name='app_download'),
    path('api/v1/', include('api.urls')),
    path('', include('dashboard.urls')),
    path('accounts/', include('accounts.urls')),
    path('clientes/', include('clients.urls')),
    path('bonos/', include('bonos.urls')),
    path('metricas/', include('metrics.urls')),
    path('agenda/', include('agenda.urls')),
    path('planes/', include('plans.urls')),

    # Los textos legales están en la web de TraCoach, en una sola copia. La app y la
    # ficha de la App Store enlazan aquí, así que estas direcciones se mantienen.
    path('legal/privacidad/', RedirectView.as_view(url=f'{settings.SITE_PRODUCT_URL}/privacidad/'), name='privacy'),
    path('legal/terminos/', RedirectView.as_view(url=f'{settings.SITE_PRODUCT_URL}/terminos/'), name='terms'),
]
