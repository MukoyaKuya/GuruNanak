from django.contrib import admin

from .models import LeaveBalance, LeaveRequest, ShiftAssignment, ShiftTemplate, StaffCredential

admin.site.register(ShiftTemplate)
admin.site.register(ShiftAssignment)
admin.site.register(LeaveBalance)
admin.site.register(LeaveRequest)
admin.site.register(StaffCredential)
