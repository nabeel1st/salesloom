import { useId, useRef, type KeyboardEvent, type ReactNode } from 'react';
import './tabs.css';

/**
 * Tabs switch between views of the same thing (a bid's Overview / Requirements / Clauses). Arrow keys, Home and End
 * move between tabs; the selected tab is the only one in the Tab order.
 *
 *    <Tabs label="Bid views" value={tab} onChange={setTab}
 *      items={[{ id: 'overview', label: 'Overview' }, { id: 'requirements', label: 'Requirements', count: 12 }]} />
 *    <TabPanel tabsId={…}>…</TabPanel>      // optional: links the panel to its tab for screen readers
 */

export interface TabItem<T extends string> {
  id: T;
  label: ReactNode;
  /** A count after the label; `attention` highlights it (items waiting for the person). */
  count?: number;
  attention?: boolean;
}

interface TabsProps<T extends string> {
  items: Array<TabItem<T>>;
  value: T;
  onChange: (id: T) => void;
  /** Accessible name of the tab list ("Bid views"). */
  label: string;
  /** Shared with TabPanel so the panel is labelled by its tab. */
  id?: string;
  className?: string;
}

export function Tabs<T extends string>({ items, value, onChange, label, id, className = '' }: TabsProps<T>) {
  const auto = useId();
  const base = id || auto;
  const refs = useRef<Array<HTMLButtonElement | null>>([]);

  const onKeyDown = (e: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const last = items.length - 1;
    const next = e.key === 'ArrowRight' ? (index === last ? 0 : index + 1)
      : e.key === 'ArrowLeft' ? (index === 0 ? last : index - 1)
        : e.key === 'Home' ? 0 : e.key === 'End' ? last : -1;
    if (next < 0) return;
    e.preventDefault();
    refs.current[next]?.focus();
    onChange(items[next].id);
  };

  return (
    <div role="tablist" aria-label={label} className={`ui-tabs ${className}`.trim()}>
      {items.map((item, i) => {
        const selected = item.id === value;
        return (
          <button
            key={item.id}
            ref={(el) => { refs.current[i] = el; }}
            type="button"
            role="tab"
            id={`${base}-tab-${item.id}`}
            aria-selected={selected}
            aria-controls={`${base}-panel`}
            tabIndex={selected ? 0 : -1}
            className={`ui-tab ${selected ? 'is-selected' : ''}`}
            onClick={() => onChange(item.id)}
            onKeyDown={(e) => onKeyDown(e, i)}
          >
            <span>{item.label}</span>
            {typeof item.count === 'number' && item.count > 0 && (
              <span className={`ui-tab-count ${item.attention ? 'is-attention' : ''}`}>{item.count}</span>
            )}
          </button>
        );
      })}
    </div>
  );
}

/** The content of the selected tab. Pass the same `tabsId` given to Tabs (`id`) and the selected tab's id. */
export function TabPanel({ tabsId, selected, className = '', children }: {
  tabsId: string; selected: string; className?: string; children: ReactNode;
}) {
  return (
    <div role="tabpanel" id={`${tabsId}-panel`} aria-labelledby={`${tabsId}-tab-${selected}`} className={className}>
      {children}
    </div>
  );
}
