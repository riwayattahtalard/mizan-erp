from django.contrib import admin

from .models import Appointment, PlanningMailLog


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ('date', 'start_time', 'end_time', 'agent', 'client', 'status', 'check_in_at', 'check_out_at')
    list_filter = ('status', 'date', 'company')
    search_fields = ('agent__first_name', 'agent__last_name', 'client__name')
    date_hierarchy = 'date'


@admin.register(PlanningMailLog)
class PlanningMailLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'company', 'client', 'month', 'sent_to', 'trigger', 'success')
    list_filter = ('trigger', 'success', 'company')
    search_fields = ('client__name', 'sent_to')
