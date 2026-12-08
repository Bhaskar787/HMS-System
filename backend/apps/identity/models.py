from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """Custom user model. Defined now so it can be extended later."""
    pass
