from django.conf import settings

# Real password hashing is deliberately slow; tests do not need that.
settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
