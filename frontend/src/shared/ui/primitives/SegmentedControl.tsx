import { useId, type ReactNode } from 'react';
import './tabs.css';

/**
 * A small set of mutually exclusive options shown together: filters ("All · Errors · Warnings") and settings
 * ("Light · Dark · System"). Native radios, so arrow keys move the choice. Use Tabs to switch between views.
 */

export interface SegmentedOption<T extends string> {
  value: T;
  label: ReactNode;
  icon?: ReactNode;
  count?: number;
}

interface SegmentedControlProps<T extends string> {
  /** Accessible name of the group ("Theme", "Log level"). */
  label: string;
  options: Array<SegmentedOption<T>>;
  value: T;
  onChange: (value: T) => void;
  size?: 'sm' | 'md';
  className?: string;
}

export function SegmentedControl<T extends string>({ label, options, value, onChange, size = 'md', className = '' }: SegmentedControlProps<T>) {
  const name = useId();
  return (
    <fieldset className={`ui-segmented size-${size} ${className}`.trim()}>
      <legend className="ui-visually-hidden">{label}</legend>
      {options.map((option) => (
        <label key={option.value} className={`ui-segmented-option ${option.value === value ? 'is-selected' : ''}`}>
          <input type="radio" name={name} value={option.value} checked={option.value === value}
            onChange={() => onChange(option.value)} />
          {option.icon}
          <span>{option.label}</span>
          {typeof option.count === 'number' && <span className="ui-segmented-count">{option.count}</span>}
        </label>
      ))}
    </fieldset>
  );
}
