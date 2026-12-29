import type { ButtonHTMLAttributes, ReactNode, Ref } from 'react';
import { Spinner } from './Spinner';
import { Tooltip } from './Tooltip';
import './button.css';

/**
 * The app's buttons. One primary action per area; destructive actions use `danger` (solid, in a confirmation) or
 * `danger-secondary` (the trigger that opens the confirmation).
 *
 *    <Button variant="primary" icon={<FiPlay />} onClick={start}>Start sweep</Button>
 *    <Button loading={saving}>Save changes</Button>            // spinner, disabled, label kept
 *    <IconButton label="Refresh" icon={<FiRefreshCw />} />     // label = accessible name + tooltip
 */

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'danger-secondary' | 'link';
export type ButtonSize = 'sm' | 'md' | 'lg';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  /** Icon before the label (replaced by a spinner while loading). */
  icon?: ReactNode;
  /** Icon after the label (e.g. an arrow for "open"). */
  iconEnd?: ReactNode;
  /** Shows a spinner and blocks clicks (no double submits). */
  loading?: boolean;
  /** For toggle buttons: on / off. */
  pressed?: boolean;
  fullWidth?: boolean;
  ref?: Ref<HTMLButtonElement>;
}

export function Button({
  variant = 'secondary',
  size = 'md',
  icon,
  iconEnd,
  loading = false,
  pressed,
  fullWidth = false,
  disabled,
  className = '',
  type = 'button',
  children,
  ref,
  ...rest
}: ButtonProps) {
  return (
    <button
      ref={ref}
      type={type}
      className={`ui-btn variant-${variant} size-${size}${fullWidth ? ' is-full' : ''} ${className}`.trim()}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      aria-pressed={pressed}
      {...rest}
    >
      {loading ? <Spinner size={size === 'lg' ? 16 : 14} /> : icon}
      {children}
      {iconEnd}
    </button>
  );
}

export interface IconButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'children'> {
  /** What the button does ("Refresh", "Close"): its accessible name and tooltip. */
  label: string;
  icon: ReactNode;
  variant?: 'secondary' | 'ghost' | 'danger-secondary' | 'primary';
  size?: ButtonSize;
  loading?: boolean;
  pressed?: boolean;
  /** Tooltip text when it should say more than the label; `false` hides the tooltip. */
  tooltip?: ReactNode | false;
  ref?: Ref<HTMLButtonElement>;
}

/** A square icon-only button. Always has a label (screen readers) and a tooltip (everyone else). */
export function IconButton({
  label,
  icon,
  variant = 'ghost',
  size = 'md',
  loading = false,
  pressed,
  tooltip,
  disabled,
  className = '',
  type = 'button',
  ref,
  ...rest
}: IconButtonProps) {
  const button = (
    <button
      ref={ref}
      type={type}
      className={`ui-icon-btn variant-${variant} size-${size} ${className}`.trim()}
      aria-label={label}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      aria-pressed={pressed}
      {...rest}
    >
      {loading ? <Spinner size={size === 'sm' ? 13 : 15} /> : icon}
    </button>
  );
  return tooltip === false ? button : <Tooltip content={tooltip ?? label}>{button}</Tooltip>;
}
