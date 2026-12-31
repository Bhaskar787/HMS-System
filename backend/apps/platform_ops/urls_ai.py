from django.urls import path

from . import views_ai

urlpatterns = [
    path("config/", views_ai.ai_config, name="ai-config"),
    path("consents/", views_ai.ai_consents, name="ai-consents"),
    path("suggestions/", views_ai.ai_suggestions, name="ai-suggestions"),
    path("suggestions/<uuid:suggestion_id>/review/", views_ai.ai_suggestion_review, name="ai-suggestion-review"),
    path("audit-logs/", views_ai.ai_audit_logs, name="ai-audit-logs"),
]
