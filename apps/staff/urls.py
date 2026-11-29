from django.urls import path

from . import views

app_name = "staff"

urlpatterns = [
    path("", views.WorkforceDashboardView.as_view(), name="dashboard"),
    path("roster/", views.RosterListView.as_view(), name="roster_list"),
    path("roster/assign/", views.AssignShiftView.as_view(), name="assign_shift"),
    path("shifts/<uuid:pk>/clock/", views.ShiftClockView.as_view(), name="shift_clock"),
    path("leave/", views.LeaveListView.as_view(), name="leave_list"),
    path("leave/apply/", views.ApplyLeaveView.as_view(), name="apply_leave"),
    path("leave/<uuid:pk>/review/", views.ReviewLeaveView.as_view(), name="review_leave"),
    path("leave/<uuid:pk>/cancel/", views.CancelLeaveView.as_view(), name="cancel_leave"),
    path("credentials/", views.CredentialListView.as_view(), name="credential_list"),
    path("credentials/add/", views.AddCredentialView.as_view(), name="add_credential"),
]
