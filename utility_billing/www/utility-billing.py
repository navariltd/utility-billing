"""Context for the Rental Billing portal SPA served at ``/utility-billing``.

The SPA is bootstrapped like the other Frappe single page apps in this bench: the
standard Frappe session boot (built by ``frappe.sessions.get()``) is embedded in
the page, so the React app can read the session user and the user's roles without
an extra round trip.
"""

import json
import re
from html import escape

import frappe
import frappe.sessions
from frappe import _

from utility_billing.branding import get_portal_branding, json_for_script

no_cache = 1

# The boot payload is embedded inside a script tag; strip anything that could
# prematurely close it.
SCRIPT_TAG_PATTERN = re.compile(r"\<script[^<]*\</script\>")
CLOSING_SCRIPT_TAG_PATTERN = re.compile(r"</script\>")

ICON_URL = "/assets/utility_billing/logo.png"


def get_context(context):
	context.update(_get_page_context())
	return context


@frappe.whitelist(methods=["POST"], allow_guest=True)
def get_context_for_dev():
	"""Return the boot payload for local (Vite) development."""
	if not frappe.conf.developer_mode:
		frappe.throw(_("This method is only meant for developer mode"))

	return _get_boot()


def _get_page_context() -> dict:
	"""Build the template context for the portal page."""
	boot = _get_boot()
	branding = get_portal_branding()
	escaped_title = escape(branding["title"], quote=True)
	escaped_favicon = escape(branding["favicon"], quote=True)

	return {
		"boot": _serialize_boot(boot),
		"csrf_token": frappe.sessions.get_csrf_token(),
		"app_name": escaped_title,
		"icon_96": escaped_favicon,
		"apple_touch_icon": escaped_favicon,
		"mask_icon": escaped_favicon,
		"favicon_svg": escaped_favicon,
		"favicon_ico": escaped_favicon,
		"branding_json": json_for_script(branding),
		"sitename": boot.get("sitename") or frappe.local.site,
		"preload_links": "",
	}


def _get_boot() -> dict:
	"""Return the Frappe boot payload for the current session."""
	if frappe.session.user == "Guest":
		return frappe.website.utils.get_boot_data()

	try:
		return frappe.sessions.get()
	except Exception as e:
		raise frappe.SessionBootFailed from e


def _serialize_boot(boot: dict) -> str:
	"""Serialize the boot payload for embedding as ``JSON.parse(<payload>)``."""
	boot_json = frappe.as_json(boot, indent=None, separators=(",", ":"))
	boot_json = SCRIPT_TAG_PATTERN.sub("", boot_json)
	boot_json = CLOSING_SCRIPT_TAG_PATTERN.sub("", boot_json)

	return json.dumps(boot_json)
