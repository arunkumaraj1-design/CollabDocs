from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower

from core.models import UUIDModel


class User(UUIDModel, AbstractUser):
    email = models.EmailField("email address")
    bio = models.TextField(blank=True, max_length=500)

    REQUIRED_FIELDS = ["email"]

    class Meta:
        ordering = ["username"]
        constraints = [models.UniqueConstraint(Lower("email"), name="unique_user_email_ci")]

    def __str__(self):
        return self.username
