from django.contrib import admin

from .models import Center


def only_platform(request):
    """
    /admin/ muestra los datos de todos los centros, así que es solo para quien
    lleva la plataforma: ni un `is_staff` ni un superusuario de un centro entran.
    """
    return request.user.is_authenticated and request.user.is_active and request.user.is_staff and request.user.is_platform


admin.site.has_permission = only_platform
admin.site.site_header = 'TraCoach · Plataforma'
admin.site.site_title = 'TraCoach'


@admin.register(Center)
class CenterAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'address', 'created_at')
    search_fields = ('name', 'slug')
    prepopulated_fields = {'slug': ('name',)}
