from __future__ import annotations

import os
from io import BytesIO
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from PIL import Image

from utility_billing.branding import (
	APP_NAME,
	CACHE_KEY,
	LOGO_FIELD,
	SETTINGS_DOCTYPE,
	TITLE_FIELD,
	apply_branding_to_boot,
	get_app_branding,
	get_default_branding,
)


def _make_image_bytes(
	fmt: str = "PNG",
	size: tuple[int, int] = (64, 64),
	color: tuple[int, int, int] = (20, 90, 160),
) -> bytes:
	buf = BytesIO()
	img = Image.new("RGBA" if fmt == "PNG" else "RGB", size, color)
	img.save(buf, format=fmt)
	return buf.getvalue()


def _attach_public_file(
	filename: str,
	content: bytes,
	*,
	is_private: int = 0,
	attached_to_doctype: str | None = SETTINGS_DOCTYPE,
	attached_to_name: str | None = SETTINGS_DOCTYPE,
	attached_to_field: str | None = LOGO_FIELD,
):
	return frappe.get_doc(
		{
			"doctype": "File",
			"file_name": filename,
			"is_private": is_private,
			"attached_to_doctype": attached_to_doctype,
			"attached_to_name": attached_to_name,
			"attached_to_field": attached_to_field,
			"content": content,
		}
	).insert(ignore_permissions=True)


def _make_user(email: str, roles: list[str]):
	if frappe.db.exists("User", email):
		user = frappe.get_doc("User", email)
		user.roles = []
		for role in roles:
			user.append("roles", {"role": role})
		user.save(ignore_permissions=True)
		return user
	return frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": "Test",
			"last_name": "Branding",
			"enabled": 1,
			"send_welcome_email": 0,
			"roles": [{"role": role} for role in roles],
		}
	).insert(ignore_permissions=True)


class TestUtilityBillingBranding(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		doc = frappe.get_single(SETTINGS_DOCTYPE)
		doc.set(TITLE_FIELD, "")
		doc.set(LOGO_FIELD, "")
		doc.save(ignore_permissions=True)
		frappe.cache.delete_value(CACHE_KEY)

	def test_b01_b02_defaults_and_independent_override_clear(self):
		default_title, default_logo = get_default_branding()
		self.assertEqual(default_title, "Utility & Rental")
		self.assertEqual(default_logo, "/assets/utility_billing/logo.png")
		self.assertEqual(
			get_app_branding(), {"app_name": APP_NAME, "title": default_title, "logo": default_logo}
		)

		file_doc = _attach_public_file(
			"utility_billing-logo.png", _make_image_bytes("PNG", color=(15, 30, 45))
		)
		doc = frappe.get_single(SETTINGS_DOCTYPE)
		doc.set(TITLE_FIELD, "  Custom Brand  ")
		doc.set(LOGO_FIELD, file_doc.file_url)
		doc.save()

		b = get_app_branding()
		self.assertEqual(b["title"], "Custom Brand")
		self.assertTrue(b["logo"].startswith(f"{file_doc.file_url}?v="))

		doc.set(TITLE_FIELD, "")
		doc.save()
		b = get_app_branding()
		self.assertEqual(b["title"], default_title)
		self.assertTrue(b["logo"].startswith(f"{file_doc.file_url}?v="))

		doc.set(LOGO_FIELD, "")
		doc.save()
		self.assertEqual(
			get_app_branding(), {"app_name": APP_NAME, "title": default_title, "logo": default_logo}
		)

	def test_b03_b19_role_enforcement(self):
		_make_user("sysmgr_utility_billing@example.com", ["System Manager"])
		_make_user("nonadmin_utility_billing@example.com", ["Utility Manager"])

		frappe.set_user("sysmgr_utility_billing@example.com")
		doc = frappe.get_single(SETTINGS_DOCTYPE)
		doc.set(TITLE_FIELD, "Admin Brand")
		doc.save()
		self.assertEqual(get_app_branding()["title"], "Admin Brand")

		frappe.set_user("nonadmin_utility_billing@example.com")
		doc = frappe.get_single(SETTINGS_DOCTYPE)
		doc.months_in_advance_to_notify_of_tenancy_ending = 4
		doc.save()
		self.assertEqual(get_app_branding()["title"], "Admin Brand")
		doc.set(TITLE_FIELD, "Evil")
		doc.save()
		self.assertEqual(get_app_branding()["title"], "Admin Brand")
		doc.flags.ignore_permlevel_for_fields = [TITLE_FIELD]
		doc.set(TITLE_FIELD, "Evil")
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	def test_b05_b06_b07_b18_validation_and_disk_fallback(self):
		_default_title, default_logo = get_default_branding()
		for bad_title in ("A" * 81, "Bad\nTitle", "<script>alert(1)</script>"):
			bad_doc = frappe.get_single(SETTINGS_DOCTYPE)
			bad_doc.set(TITLE_FIELD, bad_title)
			with self.assertRaises(frappe.ValidationError):
				bad_doc.save()

		for bad_url in (
			"https://evil.example.com/a.png",
			"data:image/png;base64,AA==",
			"/private/files/a.png",
		):
			bad_doc = frappe.get_single(SETTINGS_DOCTYPE)
			bad_doc.set(LOGO_FIELD, bad_url)
			with self.assertRaises(frappe.ValidationError):
				bad_doc.save()

		priv = _attach_public_file(
			"utility_billing-priv.png", _make_image_bytes("PNG", color=(50, 60, 70)), is_private=1
		)
		bad_doc = frappe.get_single(SETTINGS_DOCTYPE)
		bad_doc.set(LOGO_FIELD, priv.file_url)
		with self.assertRaises(frappe.ValidationError):
			bad_doc.save()
		self.assertEqual(frappe.db.get_value("File", priv.name, "is_private"), 1)

		svg = _attach_public_file(
			"utility_billing-spoof.png", b"<svg xmlns='http://www.w3.org/2000/svg'></svg>"
		)
		bad_doc = frappe.get_single(SETTINGS_DOCTYPE)
		bad_doc.set(LOGO_FIELD, svg.file_url)
		with self.assertRaises(frappe.ValidationError):
			bad_doc.save()

		temp = _attach_public_file(
			"utility_billing-temp.webp", _make_image_bytes("WEBP", color=(80, 90, 100))
		)
		ok_doc = frappe.get_single(SETTINGS_DOCTYPE)
		ok_doc.set(TITLE_FIELD, "Live Title")
		ok_doc.set(LOGO_FIELD, temp.file_url)
		ok_doc.save()
		self.assertTrue(get_app_branding()["logo"].startswith(temp.file_url))

		disk_path = frappe.get_site_path("public", "files", os.path.basename(temp.file_url))
		os.remove(disk_path)
		fallback = get_app_branding()
		self.assertEqual(fallback["title"], "Live Title")
		self.assertEqual(fallback["logo"], default_logo)

	def test_b08_b09_boot_overlay_isolated_from_sibling_apps(self):
		default_title, default_logo = get_default_branding()
		doc = frappe.get_single(SETTINGS_DOCTYPE)
		doc.set(TITLE_FIELD, "Branded App")
		doc.save()

		sibling = {
			"app_name": "erpnext",
			"app_title": "ERPNext",
			"app_logo_url": "/assets/erpnext/images/erpnext-logo.svg",
			"on_apps_screen": True,
			"dock": [],
		}
		bootinfo = frappe._dict(
			app_data=[
				dict(sibling),
				{
					"app_name": APP_NAME,
					"app_title": default_title,
					"app_logo_url": default_logo,
					"on_apps_screen": True,
					"dock": [],
				},
			],
			desktop_icons=[
				{
					"name": "Utility & Rental",
					"label": "Utility & Rental",
					"icon_type": "Link",
					"app": APP_NAME,
					"standard": 1,
					"logo_url": default_logo,
				}
			],
		)
		with patch("frappe.get_installed_apps", return_value=["frappe", "erpnext", APP_NAME]):
			apply_branding_to_boot(bootinfo)

		self.assertEqual(bootinfo.app_data[0], sibling)
		self.assertEqual(bootinfo.app_data[1]["app_title"], "Branded App")
		self.assertEqual(bootinfo.desktop_icons[0]["label"], "Branded App")
