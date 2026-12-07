from __future__ import annotations

import hashlib
import os
import posixpath
import unicodedata
import warnings
from io import BytesIO

import frappe
from frappe import _
from PIL import Image, UnidentifiedImageError

APP_NAME = "utility_billing"
SETTINGS_DOCTYPE = "Utility Billing Settings"
TITLE_FIELD = "app_title"
LOGO_FIELD = "app_logo"
CACHE_KEY = "utility_billing_app_branding"

MAX_TITLE_LENGTH = 80
MAX_LOGO_BYTES = 2 * 1024 * 1024  # 2 MiB
MAX_LOGO_DIMENSION = 2048
MAX_IMAGE_PIXELS = MAX_LOGO_DIMENSION * MAX_LOGO_DIMENSION
ALLOWED_IMAGE_FORMATS = frozenset({"PNG", "JPEG", "WEBP"})

_FALLBACK_TITLE = "Utility & Rental"
_FALLBACK_LOGO = "/assets/utility_billing/logo.png"
_DESKTOP_ICON_NAME = "Utility & Rental"


def get_default_branding() -> tuple[str, str]:
	"""Return shipped default (title, logo) from utility_billing.hooks."""
	from utility_billing import hooks as app_hooks

	entries = getattr(app_hooks, "add_to_apps_screen", None) or []
	primary = entries[0] if entries else {}
	default_title = primary.get("title") or getattr(app_hooks, "app_title", None) or _FALLBACK_TITLE
	default_logo = primary.get("logo") or getattr(app_hooks, "app_logo_url", None) or _FALLBACK_LOGO
	return default_title, default_logo


def _is_branding_admin() -> bool:
	user = frappe.session.user
	if not user or user == "Guest":
		return False
	if user == "Administrator":
		return True
	return "System Manager" in frappe.get_roles(user)


def validate_and_normalize_title(value: str | None) -> str:
	"""Validate and normalize app title (trimmed plain text, max 80 chars, no controls/markup)."""
	if value is None:
		return ""
	if not isinstance(value, str):
		frappe.throw(_("App Title must be plain text."), frappe.ValidationError)

	title = value.strip()
	if not title:
		return ""

	if len(title) > MAX_TITLE_LENGTH:
		frappe.throw(
			_("App Title cannot exceed {0} characters.").format(MAX_TITLE_LENGTH),
			frappe.ValidationError,
		)

	for ch in title:
		if ord(ch) < 32 or ord(ch) == 127 or unicodedata.category(ch) in ("Cc", "Cf"):
			frappe.throw(_("App Title cannot contain control characters."), frappe.ValidationError)

	if "<" in title or ">" in title:
		frappe.throw(_("App Title cannot contain HTML or markup characters."), frappe.ValidationError)

	return title


def _validate_public_file_url(logo_url: str) -> None:
	if not logo_url.startswith("/files/"):
		frappe.throw(
			_("App Logo must be a local public file upload under /files/."),
			frappe.ValidationError,
		)
	if any(ch in logo_url for ch in ("?", "#", "\\", "\x00")) or ".." in logo_url:
		frappe.throw(_("App Logo path is invalid."), frappe.ValidationError)
	if any(ord(ch) < 32 or ord(ch) == 127 for ch in logo_url):
		frappe.throw(_("App Logo path contains invalid characters."), frappe.ValidationError)
	if posixpath.normpath(logo_url) != logo_url:
		frappe.throw(_("App Logo path is invalid."), frappe.ValidationError)


def _resolve_public_file_path(logo_url: str) -> str:
	public_files_root = os.path.realpath(frappe.get_site_path("public", "files"))
	rel_path = logo_url[len("/files/") :]
	if not rel_path or rel_path.startswith("/"):
		frappe.throw(_("App Logo path is invalid."), frappe.ValidationError)

	candidate = os.path.realpath(os.path.join(public_files_root, rel_path))
	if os.path.commonpath([public_files_root, candidate]) != public_files_root:
		frappe.throw(_("App Logo path is outside public files."), frappe.ValidationError)
	if not os.path.isfile(candidate):
		frappe.throw(_("App Logo file could not be found on disk."), frappe.ValidationError)
	return candidate


def _decode_and_verify_raster_image(file_path: str) -> tuple[bytes, int, int]:
	file_size = os.path.getsize(file_path)
	if file_size <= 0 or file_size > MAX_LOGO_BYTES:
		frappe.throw(
			_("App Logo must be a non-empty image up to {0} MiB.").format(MAX_LOGO_BYTES // (1024 * 1024)),
			frappe.ValidationError,
		)

	with open(file_path, "rb") as handle:  # nosemgrep
		raw = handle.read(MAX_LOGO_BYTES + 1)

	if not raw or len(raw) > MAX_LOGO_BYTES:
		frappe.throw(
			_("App Logo must be a non-empty image up to {0} MiB.").format(MAX_LOGO_BYTES // (1024 * 1024)),
			frappe.ValidationError,
		)

	head = raw[:512].lstrip().lower()
	if head.startswith(b"<svg") or head.startswith(b"<?xml") or b"<svg" in head:
		frappe.throw(
			_("SVG uploads are not allowed for App Logo. Use PNG, JPEG or WebP."),
			frappe.ValidationError,
		)

	try:
		with warnings.catch_warnings():
			warnings.simplefilter("error", Image.DecompressionBombWarning)
			with Image.open(BytesIO(raw)) as img:
				if img.format not in ALLOWED_IMAGE_FORMATS:
					frappe.throw(
						_("App Logo must be a valid PNG, JPEG or WebP image."),
						frappe.ValidationError,
					)
				width, height = img.size
				if (
					width < 1
					or height < 1
					or width > MAX_LOGO_DIMENSION
					or height > MAX_LOGO_DIMENSION
					or width * height > MAX_IMAGE_PIXELS
				):
					frappe.throw(
						_("App Logo dimensions must not exceed {0} x {0} pixels.").format(MAX_LOGO_DIMENSION),
						frappe.ValidationError,
					)
				img.verify()

			with Image.open(BytesIO(raw)) as img_load:
				img_load.load()
	except frappe.ValidationError:
		raise
	except (
		Image.DecompressionBombError,
		Image.DecompressionBombWarning,
		UnidentifiedImageError,
		OSError,
		ValueError,
		SyntaxError,
	):
		frappe.throw(_("App Logo must be a valid PNG, JPEG or WebP image."), frappe.ValidationError)

	return raw, os.stat(file_path).st_mtime_ns, file_size


def _get_owned_public_file_record(logo_url: str) -> dict:
	records = frappe.get_all(
		"File",
		filters={"file_url": logo_url},
		fields=[
			"name",
			"file_url",
			"is_private",
			"attached_to_doctype",
			"attached_to_name",
			"attached_to_field",
			"content_hash",
			"file_size",
		],
	)
	if not records:
		frappe.throw(_("App Logo must reference an uploaded public File."), frappe.ValidationError)

	public_records = [r for r in records if not r.get("is_private")]
	if not public_records:
		frappe.throw(_("Private files cannot be used as App Logo."), frappe.ValidationError)

	owned = [
		r
		for r in public_records
		if r.get("attached_to_doctype") == SETTINGS_DOCTYPE
		and r.get("attached_to_name") == SETTINGS_DOCTYPE
		and r.get("attached_to_field") in (LOGO_FIELD, None, "")
	]
	if not owned:
		frappe.throw(
			_("App Logo must be uploaded directly to {0}.").format(SETTINGS_DOCTYPE),
			frappe.ValidationError,
		)
	return owned[0]


def validate_logo(value: str | None) -> tuple[str, str | None, str | None]:
	"""Validate logo URL, File ownership, and actual raster bytes."""
	if value is None:
		return "", None, None
	if not isinstance(value, str):
		frappe.throw(_("App Logo must be a valid file path."), frappe.ValidationError)

	logo_url = value.strip()
	if not logo_url:
		return "", None, None

	_validate_public_file_url(logo_url)
	file_rec = _get_owned_public_file_record(logo_url)
	disk_path = _resolve_public_file_path(logo_url)
	raw, _mtime_ns, _file_size = _decode_and_verify_raster_image(disk_path)
	version_hash = (file_rec.get("content_hash") or hashlib.sha256(raw).hexdigest())[:8]
	return logo_url, disk_path, version_hash


def _get_persisted_branding_values() -> tuple[str, str]:
	try:
		old_title = frappe.db.get_single_value(SETTINGS_DOCTYPE, TITLE_FIELD, cache=False)
		old_logo = frappe.db.get_single_value(SETTINGS_DOCTYPE, LOGO_FIELD, cache=False)
	except Exception:
		return "", ""
	return (old_title or ""), (old_logo or "")


def validate_branding(doc, method=None) -> None:
	"""Enforce System Manager authorization and validate changed branding fields."""
	old_title, old_logo = _get_persisted_branding_values()
	raw_title = doc.get(TITLE_FIELD)
	raw_logo = doc.get(LOGO_FIELD)

	incoming_title_raw = (
		"" if raw_title is None else str(raw_title) if not isinstance(raw_title, str) else raw_title
	)
	incoming_logo_raw = (
		"" if raw_logo is None else str(raw_logo) if not isinstance(raw_logo, str) else raw_logo
	)

	title_changed = incoming_title_raw != old_title
	logo_changed = incoming_logo_raw != old_logo

	if not title_changed and not logo_changed:
		return

	if not _is_branding_admin():
		frappe.throw(
			_("Only System Managers can modify {0} branding.").format(_FALLBACK_TITLE),
			frappe.PermissionError,
		)

	if title_changed:
		doc.set(TITLE_FIELD, validate_and_normalize_title(raw_title))
	if logo_changed:
		logo_url, _disk_path, _version = validate_logo(raw_logo)
		doc.set(LOGO_FIELD, logo_url)


def _clear_branding_cache() -> None:
	frappe.cache.delete_value(CACHE_KEY)
	frappe.cache.delete_key("bootinfo")
	frappe.cache.delete_key("desktop_icons")


def invalidate_branding_cache(doc=None, method=None) -> None:
	"""Invalidate site-scoped branding cache immediately and on transaction end."""
	frappe.cache.delete_value(CACHE_KEY)
	if hasattr(frappe.db, "after_commit"):
		frappe.db.after_commit.add(_clear_branding_cache)
	if hasattr(frappe.db, "after_rollback"):
		frappe.db.after_rollback.add(_clear_branding_cache)


def _cache_entry_is_fresh(cached: dict) -> bool:
	disk_path = cached.get("disk_path")
	if not disk_path:
		return True
	try:
		st = os.stat(disk_path)
	except OSError:
		return False
	return (
		os.path.isfile(disk_path)
		and st.st_mtime_ns == cached.get("mtime_ns")
		and st.st_size == cached.get("file_size")
	)


def get_app_branding() -> dict[str, str]:
	"""Return read-only, site-scoped {app_name, title, logo} with safe fallback."""
	cached = frappe.cache.get_value(CACHE_KEY)
	if isinstance(cached, dict) and _cache_entry_is_fresh(cached):
		return {
			"app_name": APP_NAME,
			"title": cached["title"],
			"logo": cached["logo"],
		}

	default_title, default_logo = get_default_branding()
	raw_title, raw_logo = _get_persisted_branding_values()

	resolved_title = default_title
	if raw_title:
		try:
			normalized = validate_and_normalize_title(raw_title)
			if normalized:
				resolved_title = normalized
		except Exception as exc:
			frappe.logger("utility_billing.branding").warning(
				f"Invalid {APP_NAME} branding title; using default ({type(exc).__name__})"
			)

	resolved_logo = default_logo
	disk_path = None
	mtime_ns = None
	file_size = None
	if raw_logo:
		try:
			logo_url, disk_path, version_hash = validate_logo(raw_logo)
			if logo_url:
				st = os.stat(disk_path)
				mtime_ns = st.st_mtime_ns
				file_size = st.st_size
				resolved_logo = f"{logo_url}?v={version_hash}" if version_hash else logo_url
		except Exception as exc:
			disk_path = None
			frappe.logger("utility_billing.branding").warning(
				f"Invalid {APP_NAME} branding logo; using default ({type(exc).__name__})"
			)

	frappe.cache.set_value(
		CACHE_KEY,
		{
			"title": resolved_title,
			"logo": resolved_logo,
			"disk_path": disk_path,
			"mtime_ns": mtime_ns,
			"file_size": file_size,
		},
	)

	return {
		"app_name": APP_NAME,
		"title": resolved_title,
		"logo": resolved_logo,
	}


def apply_branding_to_boot(bootinfo) -> None:
	"""Overlay Utility & Rental branding onto request-local bootinfo for authorized users."""
	if not bootinfo or frappe.session.user == "Guest":
		return
	if APP_NAME not in frappe.get_installed_apps():
		return

	try:
		branding = get_app_branding()
	except Exception as exc:
		frappe.logger("utility_billing.branding").warning(
			f"Failed to resolve {APP_NAME} branding for boot ({type(exc).__name__})"
		)
		return

	app_data = bootinfo.get("app_data")
	if isinstance(app_data, list):
		new_app_data = []
		for entry in app_data:
			if isinstance(entry, dict) and entry.get("app_name") == APP_NAME:
				updated = dict(entry)
				is_permitted = bool(
					updated.get("on_apps_screen") or updated.get("app_route") or updated.get("dock")
				)
				if is_permitted:
					updated["app_title"] = branding["title"]
					updated["app_logo_url"] = branding["logo"]
				new_app_data.append(updated)
			else:
				new_app_data.append(entry)
		bootinfo["app_data"] = new_app_data

	desktop_icons = bootinfo.get("desktop_icons")
	if isinstance(desktop_icons, list):
		new_icons = []
		for icon in desktop_icons:
			if (
				isinstance(icon, dict)
				and icon.get("app") == APP_NAME
				and icon.get("standard")
				and (icon.get("icon_type") == "App" or icon.get("name") == _DESKTOP_ICON_NAME)
			):
				updated_icon = dict(icon)
				updated_icon["label"] = branding["title"]
				updated_icon["logo_url"] = branding["logo"]
				new_icons.append(updated_icon)
			else:
				new_icons.append(icon)
		bootinfo["desktop_icons"] = new_icons
