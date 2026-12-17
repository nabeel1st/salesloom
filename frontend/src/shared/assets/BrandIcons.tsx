interface BrandShieldMarkProps {
  size?: number;
  className?: string;
}

/** Crisp cobalt shield emblem for RFP Bid Studio brand lockup. */
export function BrandShieldMark({ size = 34, className = '' }: BrandShieldMarkProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 36 36"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      <rect width="36" height="36" rx="10" fill="url(#rfpStudioShieldGrad)" />
      <path
        d="M18 7.5L26 10.75V17.4C26 22.35 22.58 26.82 18 28.5C13.42 26.82 10 22.35 10 17.4V10.75L18 7.5Z"
        stroke="white"
        strokeWidth="1.9"
        strokeLinejoin="round"
        fill="rgba(255,255,255,0.12)"
      />
      <path
        d="M15.1 18.1L17.15 20.15L21.3 15.6"
        stroke="white"
        strokeWidth="1.9"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <defs>
        <linearGradient id="rfpStudioShieldGrad" x1="0" y1="0" x2="36" y2="36" gradientUnits="userSpaceOnUse">
          <stop stopColor="#2563EB" />
          <stop offset="1" stopColor="#1D4ED8" />
        </linearGradient>
      </defs>
    </svg>
  );
}
