from django.conf import settings
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination


class AppointmentPagination(PageNumberPagination):
    page_size = settings.APPOINTMENT_PAGE_SIZE
    page_size_query_param = "page_size"
    max_page_size = settings.APPOINTMENT_MAX_PAGE_SIZE

    def paginate_queryset(self, queryset, request, view=None):
        for name in ("page", "page_size"):
            value = request.query_params.get(name)
            if value is not None and (not value.isascii() or not value.isdecimal() or int(value) < 1):
                raise ValidationError({name: "Must be a positive integer."})
        return super().paginate_queryset(queryset, request, view)
