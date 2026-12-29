import {
  createContext,
  useContext,
  useId,
  type InputHTMLAttributes,
  type ReactNode,
  type Ref,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from 'react';
import { FiChevronDown } from 'react-icons/fi';
import './field.css';

/**
 * Form fields. `Field` gives a control its label, hint and error; the control inside picks up the ids, so the
 * label, hint and error are announced with it.
 *
 *    <Field label="Portal name" hint="As shown on the portal" error={errors.name}>
 *      <Input value={name} onChange={…} />
 *    </Field>
 *    <Field label="Window" optional><Select …><option …/></Select></Field>
 */

interface FieldContextValue { id: string; describedBy?: string; invalid: boolean; required: boolean }
const FieldContext = createContext<FieldContextValue | null>(null);

interface FieldProps {
  label: ReactNode;
  /** One line of help under the control (replaced by the error when there is one). */
  hint?: ReactNode;
  error?: ReactNode;
  /** Marks the field "(optional)". Required fields carry no mark. */
  optional?: boolean;
  required?: boolean;
  /** Hide the label visually (it stays for screen readers), e.g. a search box with a placeholder. */
  hideLabel?: boolean;
  /** An id for the control (generated otherwise). */
  id?: string;
  className?: string;
  children: ReactNode;
}

export function Field({ label, hint, error, optional, required = false, hideLabel, id, className = '', children }: FieldProps) {
  const auto = useId();
  const controlId = id || auto;
  const hintId = `${controlId}-hint`;
  const shown = error || hint;
  return (
    <div className={`ui-field ${className}`.trim()}>
      <label htmlFor={controlId} className={hideLabel ? 'ui-visually-hidden' : 'ui-field-label'}>
        {label}
        {optional && <span className="ui-field-optional"> (optional)</span>}
      </label>
      <FieldContext.Provider value={{ id: controlId, describedBy: shown ? hintId : undefined, invalid: Boolean(error), required }}>
        {children}
      </FieldContext.Provider>
      {shown && (
        <div id={hintId} className={error ? 'ui-field-error' : 'ui-field-hint'} role={error ? 'alert' : undefined}>
          {shown}
        </div>
      )}
    </div>
  );
}

function useFieldProps(id?: string, describedBy?: string, invalid?: boolean, required?: boolean) {
  const ctx = useContext(FieldContext);
  return {
    id: id ?? ctx?.id,
    'aria-describedby': [ctx?.describedBy, describedBy].filter(Boolean).join(' ') || undefined,
    'aria-invalid': (invalid ?? ctx?.invalid) ? true : undefined,
    required: required ?? (ctx?.required || undefined),
  };
}

type ControlSize = 'sm' | 'md';

export interface InputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'size'> {
  size?: ControlSize;
  invalid?: boolean;
  /** Icon inside the start of the box (e.g. a search glass). */
  icon?: ReactNode;
  ref?: Ref<HTMLInputElement>;
}

export function Input({ size = 'md', invalid, icon, className = '', id, required, 'aria-describedby': describedBy, ref, ...rest }: InputProps) {
  const field = useFieldProps(id, describedBy, invalid, required);
  const input = <input ref={ref} className={`ui-input size-${size} ${icon ? 'has-icon' : ''} ${className}`.trim()} {...field} {...rest} />;
  if (!icon) return input;
  return (
    <span className="ui-input-wrap">
      <span className="ui-input-icon" aria-hidden="true">{icon}</span>
      {input}
    </span>
  );
}

export interface TextareaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  invalid?: boolean;
  monospace?: boolean;
  ref?: Ref<HTMLTextAreaElement>;
}

export function Textarea({ invalid, monospace, className = '', id, required, 'aria-describedby': describedBy, ref, ...rest }: TextareaProps) {
  const field = useFieldProps(id, describedBy, invalid, required);
  return <textarea ref={ref} className={`ui-input ui-textarea ${monospace ? 'is-mono' : ''} ${className}`.trim()} {...field} {...rest} />;
}

export interface SelectProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'size'> {
  size?: ControlSize;
  invalid?: boolean;
  ref?: Ref<HTMLSelectElement>;
}

export function Select({ size = 'md', invalid, className = '', id, required, 'aria-describedby': describedBy, children, ref, ...rest }: SelectProps) {
  const field = useFieldProps(id, describedBy, invalid, required);
  return (
    <span className={`ui-select size-${size} ${className}`.trim()}>
      <select ref={ref} className="ui-input" {...field} {...rest}>{children}</select>
      <FiChevronDown className="ui-select-chevron" size={14} aria-hidden="true" />
    </span>
  );
}

interface CheckProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'type' | 'size'> {
  label: ReactNode;
  /** A second line under the label. */
  description?: ReactNode;
  ref?: Ref<HTMLInputElement>;
}

/** A checkbox with its label (the whole row is clickable). */
export function Checkbox({ label, description, className = '', disabled, ref, ...rest }: CheckProps) {
  return (
    <label className={`ui-check ${disabled ? 'is-disabled' : ''} ${className}`.trim()}>
      <input ref={ref} type="checkbox" disabled={disabled} {...rest} />
      <span className="ui-check-text">
        <span>{label}</span>
        {description && <span className="ui-check-desc">{description}</span>}
      </span>
    </label>
  );
}

/** An on / off setting that applies at once (use a Checkbox inside forms that are saved later). */
export function Switch({ label, description, className = '', disabled, ref, ...rest }: CheckProps) {
  return (
    <label className={`ui-switch ${disabled ? 'is-disabled' : ''} ${className}`.trim()}>
      <input ref={ref} type="checkbox" role="switch" disabled={disabled} {...rest} />
      <span className="ui-switch-track" aria-hidden="true"><span className="ui-switch-thumb" /></span>
      <span className="ui-check-text">
        <span>{label}</span>
        {description && <span className="ui-check-desc">{description}</span>}
      </span>
    </label>
  );
}
