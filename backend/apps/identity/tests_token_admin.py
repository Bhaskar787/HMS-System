from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from .models import User, StaffProfile
from .sessions import issue_tokens
from apps.core.models import Facility


class SimpleJWTAdminSecurityTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="token-owner", password="TokenPass#2026")
        self.staff_admin = User.objects.create_user(
            username="token-admin", password="AdminPass#2026", is_staff=True, is_superuser=True
        )
        self.admin_client = self.client

    def grant_permissions(self, model, *codenames):
        content_type = ContentType.objects.get_for_model(model)
        permissions = Permission.objects.filter(
            content_type=content_type, codename__in=codenames
        )
        self.staff_admin.user_permissions.add(*permissions)

    def issue_refresh(self):
        facility, _ = Facility.objects.get_or_create(code="A01", defaults={"name": "Main", "group_code": "A01"})
        StaffProfile.objects.get_or_create(user=self.user, defaults={"staff_code": "TOKEN-1", "full_name": "Token owner", "facility": facility})
        token = issue_tokens(self.user, "staff")
        outstanding = OutstandingToken.objects.get(jti=token["jti"])
        return token, outstanding

    def test_outstanding_token_list_and_detail_never_render_raw_token(self):
        self.grant_permissions(
            OutstandingToken, "view_outstandingtoken", "change_outstandingtoken"
        )
        token, outstanding = self.issue_refresh()
        self.admin_client.force_login(self.staff_admin)

        listing = self.admin_client.get(
            reverse("admin:token_blacklist_outstandingtoken_changelist")
        )
        detail = self.admin_client.get(
            reverse(
                "admin:token_blacklist_outstandingtoken_change",
                args=[outstanding.pk],
            )
        )

        self.assertEqual(listing.status_code, 200)
        self.assertEqual(detail.status_code, 200)
        self.assertNotContains(listing, str(token))
        self.assertNotContains(detail, str(token))
        self.assertContains(detail, outstanding.jti)

    def test_outstanding_token_cannot_be_edited_through_admin(self):
        self.grant_permissions(
            OutstandingToken, "view_outstandingtoken", "change_outstandingtoken"
        )
        token, outstanding = self.issue_refresh()
        original_value = outstanding.token
        self.admin_client.force_login(self.staff_admin)

        response = self.admin_client.post(
            reverse(
                "admin:token_blacklist_outstandingtoken_change",
                args=[outstanding.pk],
            ),
            {"token": "forged-token", "_save": "Save"},
        )

        self.assertEqual(response.status_code, 403)
        outstanding.refresh_from_db()
        self.assertEqual(outstanding.token, original_value)
        self.assertEqual(OutstandingToken.objects.get(pk=outstanding.pk).jti, token["jti"])

    def test_outstanding_token_individual_and_bulk_deletion_are_blocked(self):
        self.grant_permissions(
            OutstandingToken,
            "view_outstandingtoken",
            "change_outstandingtoken",
            "delete_outstandingtoken",
        )
        token, outstanding = self.issue_refresh()
        self.admin_client.force_login(self.staff_admin)
        changelist_url = reverse("admin:token_blacklist_outstandingtoken_changelist")
        delete_url = reverse(
            "admin:token_blacklist_outstandingtoken_delete", args=[outstanding.pk]
        )

        listing = self.admin_client.get(changelist_url)
        direct_delete_get = self.admin_client.get(delete_url)
        direct_delete_post = self.admin_client.post(delete_url, {"post": "yes"})
        bulk_delete = self.admin_client.post(
            changelist_url,
            {"action": "delete_selected", "_selected_action": str(outstanding.pk)},
        )

        self.assertEqual(listing.status_code, 200)
        self.assertNotContains(listing, "delete_selected")
        self.assertEqual(direct_delete_get.status_code, 403)
        self.assertEqual(direct_delete_post.status_code, 403)
        self.assertEqual(bulk_delete.status_code, 200)
        self.assertTrue(OutstandingToken.objects.filter(pk=outstanding.pk).exists())
        outstanding.refresh_from_db()
        self.assertEqual(outstanding.jti, token["jti"])

    def test_blacklisted_token_cannot_be_deleted_directly_or_in_bulk(self):
        self.grant_permissions(
            BlacklistedToken,
            "view_blacklistedtoken",
            "add_blacklistedtoken",
            "change_blacklistedtoken",
            "delete_blacklistedtoken",
        )
        token, _ = self.issue_refresh()
        blacklisted, _ = token.blacklist()
        self.admin_client.force_login(self.staff_admin)
        changelist_url = reverse("admin:token_blacklist_blacklistedtoken_changelist")
        delete_url = reverse(
            "admin:token_blacklist_blacklistedtoken_delete", args=[blacklisted.pk]
        )

        listing = self.admin_client.get(changelist_url)
        direct_add = self.admin_client.post(
            reverse("admin:token_blacklist_blacklistedtoken_add"),
            {"token": str(token["jti"])},
        )
        direct_delete = self.admin_client.post(delete_url, {"post": "yes"})
        bulk_delete = self.admin_client.post(
            changelist_url,
            {"action": "delete_selected", "_selected_action": str(blacklisted.pk)},
        )

        self.assertEqual(listing.status_code, 200)
        self.assertEqual(direct_add.status_code, 403)
        self.assertNotContains(listing, "delete_selected")
        self.assertEqual(direct_delete.status_code, 403)
        self.assertEqual(bulk_delete.status_code, 200)
        self.assertTrue(BlacklistedToken.objects.filter(pk=blacklisted.pk).exists())
        self.assertTrue(BlacklistedToken.objects.filter(token__jti=token["jti"]).exists())

    def test_blacklisted_token_admin_change_page_is_denied(self):
        self.grant_permissions(
            BlacklistedToken, "view_blacklistedtoken", "change_blacklistedtoken"
        )
        token, _ = self.issue_refresh()
        blacklisted, _ = token.blacklist()
        self.admin_client.force_login(self.staff_admin)

        response = self.admin_client.get(
            reverse(
                "admin:token_blacklist_blacklistedtoken_change",
                args=[blacklisted.pk],
            )
        )
        edit = self.admin_client.post(
            reverse(
                "admin:token_blacklist_blacklistedtoken_change",
                args=[blacklisted.pk],
            ),
            {"_save": "Save"},
        )

        # Read-only diagnostics may be viewed, but the change endpoint must
        # reject writes even when the account has the model change permission.
        self.assertEqual(response.status_code, 200)
        self.assertEqual(edit.status_code, 403)

    def test_refresh_rotation_and_logout_blacklisting_still_work(self):
        token, _ = self.issue_refresh()
        api_client = APIClient()

        rotated = api_client.post("/api/v1/auth/refresh/", {"refresh": str(token)})

        self.assertEqual(rotated.status_code, 200, rotated.data)
        rotated_refresh = rotated.data["refresh"]
        rotated_jti = OutstandingToken.objects.get(token=rotated_refresh).jti
        self.assertNotEqual(rotated_refresh, str(token))
        self.assertTrue(BlacklistedToken.objects.filter(token__jti=token["jti"]).exists())

        logout = api_client.post(
            "/api/v1/auth/logout/", {"refresh": rotated_refresh}
        )

        self.assertIn(logout.status_code, (200, 205))
        self.assertTrue(
            BlacklistedToken.objects.filter(token__jti=rotated_jti).exists()
        )
        rejected = api_client.post(
            "/api/v1/auth/refresh/", {"refresh": rotated_refresh}
        )
        self.assertEqual(rejected.status_code, 401)
