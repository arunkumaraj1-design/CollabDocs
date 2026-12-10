from accounts.models import User

from .base import PASSWORD, BaseAPITestCase


class RegistrationAndAuthTests(BaseAPITestCase):
    payload = {"username": "newbie", "email": "newbie@example.com", "password": PASSWORD}

    def test_register_hashes_password_and_never_returns_it(self):
        response = self.client.post("/api/users/", self.payload)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertNotIn("password", response.data)
        self.assertTrue(User.objects.get(username="newbie").check_password(PASSWORD))

    def test_weak_password_rejected(self):
        response = self.client.post("/api/users/", {**self.payload, "password": "123"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data)

    def test_duplicate_email_rejected_case_insensitively(self):
        response = self.client.post("/api/users/", {**self.payload, "email": "ADMIN_USER@example.com"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.data)

    def test_cannot_register_as_staff(self):
        self.client.post("/api/users/", {**self.payload, "is_staff": True, "is_superuser": True})
        user = User.objects.get(username="newbie")
        self.assertFalse(user.is_staff or user.is_superuser)

    def test_token_obtain_refresh_and_use(self):
        tokens = self.client.post("/api/auth/token/", {"username": "admin_user", "password": PASSWORD})
        self.assertEqual(tokens.status_code, 200)
        refreshed = self.client.post("/api/auth/token/refresh/", {"refresh": tokens.data["refresh"]})
        self.assertEqual(refreshed.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {refreshed.data['access']}")
        me = self.client.get("/api/users/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data["username"], "admin_user")

    def test_wrong_password_and_missing_token_give_401(self):
        bad = self.client.post("/api/auth/token/", {"username": "admin_user", "password": "nope"})
        self.assertEqual(bad.status_code, 401)
        for url in ("/api/workspaces/", "/api/documents/", "/api/comments/", "/api/tags/",
                    "/api/audit-logs/", "/api/users/me/"):
            self.assertEqual(self.client.get(url).status_code, 401, url)


class ProfileTests(BaseAPITestCase):
    def test_email_hidden_from_other_users(self):
        self.login(self.viewer)
        other = self.client.get(f"/api/users/{self.admin.pk}/")
        self.assertEqual(other.status_code, 200)
        self.assertNotIn("email", other.data)
        own = self.client.get(f"/api/users/{self.viewer.pk}/")
        self.assertEqual(own.data["email"], "viewer_user@example.com")

    def test_update_own_profile_with_patch_and_put(self):
        self.login(self.viewer)
        url = f"/api/users/{self.viewer.pk}/"
        self.assertEqual(self.client.patch(url, {"bio": "Hi"}).data["bio"], "Hi")
        put = self.client.put(url, {"username": "viewer_user", "email": "v2@example.com"})
        self.assertEqual(put.status_code, 200, put.data)

    def test_cannot_update_someone_else(self):
        self.login(self.viewer)
        response = self.client.patch(f"/api/users/{self.admin.pk}/", {"bio": "hacked"})
        self.assertEqual(response.status_code, 403)

    def test_unknown_user_is_404(self):
        self.login(self.viewer)
        response = self.client.get("/api/users/00000000-0000-0000-0000-000000000000/")
        self.assertEqual(response.status_code, 404)

    def test_users_cannot_be_listed(self):
        self.login(self.viewer)
        self.assertEqual(self.client.get("/api/users/").status_code, 405)
