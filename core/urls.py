"""
URL configuration para TraCoach.
"""
from django.contrib import admin
from django.urls import path, include
from django.views.generic import TemplateView
from centers.views import center_logo
from .health import healthz

urlpatterns = [
    path('healthz/', healthz, name='healthz'),
    path('admin/', admin.site.urls),
    path('plataforma/', include('centers.urls')),
    path('centro/<slug:slug>/logo/', center_logo, name='center_logo'),
    path('api/v1/', include('api.urls')),
    path('', include('dashboard.urls')),
    path('accounts/', include('accounts.urls')),
    path('clientes/', include('clients.urls')),
    path('bonos/', include('bonos.urls')),
    path('metricas/', include('metrics.urls')),
    path('planes/', include('plans.urls')),

    # Páginas legales (públicas)
    path('legal/privacidad/', TemplateView.as_view(
        template_name='legal/privacy.html', extra_context={'updated': 'noviembre de 2026'}), name='privacy'),
    path('legal/terminos/', TemplateView.as_view(
        template_name='legal/terms.html', extra_context={'updated': 'noviembre de 2026'}), name='terms'),
]
