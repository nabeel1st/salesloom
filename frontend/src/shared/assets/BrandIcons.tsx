interface BrandShieldMarkProps {
  size?: number;
  className?: string;
}

/** Flat shield emblem for the RFP Bid Studio lockup. Colours come from theme tokens. */
export function BrandShieldMark({ size = 30, className = '' }: BrandShieldMarkProps) {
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
      <rect width="36" height="36" rx="9" style={{ fill: 'var(--accent)' }} />
      <path
        d="M18 8.5L25.5 11.5V17.6C25.5 22.2 22.3 26.3 18 27.8C13.7 26.3 10.5 22.2 10.5 17.6V11.5L18 8.5Z"
        style={{ stroke: 'var(--text-on-accent)' }}
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
      <path
        d="M15.2 18.1L17.2 20.1L21.1 15.9"
        style={{ stroke: 'var(--text-on-accent)' }}
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
