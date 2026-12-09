from django.contrib import admin

from .models import CalendarSyncJob, GoogleCalendarConnection, PlannedSession


@admin.register(PlannedSession)
class PlannedSessionAdmin(admin.ModelAdmin):
    list_display = ('starts_at', 'trainer', 'status', 'center')
    list_filter = ('status', 'center')


@admin.register(GoogleCalendarConnection)
class GoogleCalendarConnectionAdmin(admin.ModelAdmin):
    list_display = ('user', 'is_connected', 'account_email', 'authorization_error', 'last_verified_at')
    exclude = ('access_token', 'refresh_token')


@admin.register(CalendarSyncJob)
class CalendarSyncJobAdmin(admin.ModelAdmin):
    list_display = ('planned_session_id', 'status', 'attempts', 'last_error', 'available_at')
    list_filter = ('status',)
