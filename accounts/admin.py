from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import AdminUserCreationForm

from .models import DeviceToken, User


class CenterUserCreationForm(AdminUserCreationForm):
    """Alta desde /admin/: siempre con centro (is_superuser se marca después)."""

    class Meta(AdminUserCreationForm.Meta):
        model = User

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['center'].required = True


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    add_form = CenterUserCreationForm
    list_display = ('email', 'first_name', 'last_name', 'center', 'role', 'is_active', 'is_staff')
    list_filter = ('center', 'role', 'is_active', 'is_staff')
    search_fields = ('email', 'first_name', 'last_name', 'phone')
    ordering = ('email',)

    fieldsets = (
        (None, {'fields': ('username', 'email', 'password')}),
        ('Datos personales', {'fields': ('first_name', 'last_name', 'phone', 'avatar')}),
        ('Rol y permisos', {'fields': ('center', 'role', 'is_center_admin', 'is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        ('Fechas', {'fields': ('last_login', 'date_joined')}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('username', 'email', 'center', 'role', 'is_center_admin', 'usable_password', 'password1', 'password2'),
        }),
    )


@admin.register(DeviceToken)
class DeviceTokenAdmin(admin.ModelAdmin):
    list_display = ('user', 'platform', 'created_at', 'updated_at')
    list_filter = ('platform',)
    search_fields = ('user__email', 'token')
    readonly_fields = ('created_at', 'updated_at')
