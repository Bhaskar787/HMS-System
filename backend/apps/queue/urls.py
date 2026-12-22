from django.urls import path

from .views import IssueWalkInTicketView, NextWalkInSessionView

urlpatterns = [
    path("walk-in/next-session/", NextWalkInSessionView.as_view(), name="walk-in-next-session"),
    path("walk-in/tickets/", IssueWalkInTicketView.as_view(), name="walk-in-ticket-issue"),
]