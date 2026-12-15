import * as React from "react";
import { DEFAULT_PORTAL_LOGO, getPortalBranding } from "@/lib/branding";

interface LogoProps extends React.ImgHTMLAttributes<HTMLImageElement> {
  size?: number;
}

export function Logo({
  size = 24,
  className,
  alt,
  onError,
  ...props
}: LogoProps) {
  const branding = getPortalBranding();
  const [src, setSrc] = React.useState(branding.logo);

  return (
    <img
      src={src}
      alt={alt ?? branding.title}
      width={size}
      height={size}
      className={className}
      onError={(event) => {
        if (src !== DEFAULT_PORTAL_LOGO) {
          setSrc(DEFAULT_PORTAL_LOGO);
        }
        onError?.(event);
      }}
      {...props}
    />
  );
}
