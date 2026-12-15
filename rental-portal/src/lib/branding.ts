export const DEFAULT_PORTAL_TITLE = "Utility & Rental";
export const DEFAULT_PORTAL_LOGO = "/assets/utility_billing/logo.png";
const MAX_TITLE_LENGTH = 80;

export type PortalBranding = {
  title: string;
  logo: string;
  favicon: string;
};

let cachedBranding: PortalBranding | null = null;

function isSafeLocalUrl(value: unknown): value is string {
  return (
    typeof value === "string" &&
    value.startsWith("/") &&
    !value.startsWith("//")
  );
}

function normalizeTitle(value: unknown): string {
  if (typeof value !== "string") {
    return DEFAULT_PORTAL_TITLE;
  }
  const trimmed = value.trim();
  if (!trimmed || trimmed.length > MAX_TITLE_LENGTH) {
    return DEFAULT_PORTAL_TITLE;
  }
  return trimmed;
}

export function readPortalBranding(
  doc: Document | undefined = typeof document === "undefined"
    ? undefined
    : document,
): PortalBranding {
  const defaults: PortalBranding = {
    title: DEFAULT_PORTAL_TITLE,
    logo: DEFAULT_PORTAL_LOGO,
    favicon: DEFAULT_PORTAL_LOGO,
  };

  const el = doc?.getElementById("utility-billing-branding");
  const raw = el?.textContent?.trim();
  if (!raw) {
    return defaults;
  }

  try {
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return defaults;
    }
    const record = parsed as Record<string, unknown>;
    const title = normalizeTitle(record.title);
    const logo = isSafeLocalUrl(record.logo) ? record.logo : DEFAULT_PORTAL_LOGO;
    const favicon = isSafeLocalUrl(record.favicon) ? record.favicon : logo;
    return { title, logo, favicon };
  } catch {
    return defaults;
  }
}

export function getPortalBranding(): PortalBranding {
  if (!cachedBranding) {
    cachedBranding = readPortalBranding();
  }
  return cachedBranding;
}

export function resetPortalBrandingForTests(): void {
  cachedBranding = null;
}

export function applyDocumentBranding(
  branding: PortalBranding,
  doc: Document | undefined = typeof document === "undefined"
    ? undefined
    : document,
): void {
  if (!doc) {
    return;
  }
  doc.title = branding.title;

  const iconLinks = doc.querySelectorAll<HTMLLinkElement>(
    'link[rel="icon"], link[rel="shortcut icon"], link[rel="apple-touch-icon"], link[rel="mask-icon"]',
  );
  iconLinks.forEach((link) => {
    link.setAttribute("href", branding.favicon);
    if (link.getAttribute("rel") === "icon") {
      link.removeAttribute("type");
    }
  });
}
