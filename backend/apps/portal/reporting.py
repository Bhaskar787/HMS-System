"""Keep local OTP values out of Django's development error pages."""
from django.views.debug import SafeExceptionReporterFilter


class LocalOTPExceptionReporterFilter(SafeExceptionReporterFilter):
    def is_active(self, request):
        return True

    def get_traceback_frame_variables(self, request, tb_frame):
        return []

    def get_post_parameters(self, request):
        return {}

    def get_safe_request_meta(self, request):
        return {}

    def get_safe_settings(self):
        return {}
