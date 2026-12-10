from drf_spectacular.contrib.rest_framework_simplejwt import SimpleJWTScheme


class AuditJWTScheme(SimpleJWTScheme):
    """Expose the project's JWT auth class as Bearer auth in Swagger/OpenAPI."""

    target_class = "apps.identity.authentication.AuditJWTAuthentication"
