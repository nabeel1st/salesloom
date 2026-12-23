import { useMemo, useState, type KeyboardEvent, type ReactNode } from 'react';
import { FiChevronDown, FiPlus, FiSearch, FiTrash2, FiX } from 'react-icons/fi';
import type { FormField, FormSpec } from '../../api/knowledgeApi';

/**
 * The record form and its read-only preview, both drawn from the server's form spec (engines/knowledge/forms.py):
 * plain labels, a help line, sections, and one input per kind: dates (a month is enough), amounts, yes/no switches,
 * choices in words, tags, records picked by name, rows for lists, and the one "Can this appear in proposals?"
 * question. Ids, codes and privacy flags are never shown: the server fills them in.
 */

type Value = Record<string, unknown>;
type Option = { value: unknown; label: string; help?: string; set?: Value; match?: Record<string, unknown[]> };

// ------------------------------------------------------------------ values by path ("client.name")

export function getPath(value: unknown, path: string): unknown {
  return path.split('.').reduce<unknown>((node, key) => (node && typeof node === 'object' ? (node as Value)[key] : undefined), value);
}

export function setPath(value: Value, path: string, next: unknown): Value {
  const [key, ...rest] = path.split('.');
  if (!rest.length) return { ...value, [key]: next };
  const child = value[key] && typeof value[key] === 'object' && !Array.isArray(value[key]) ? (value[key] as Value) : {};
  return { ...value, [key]: setPath(child, rest.join('.'), next) };
}

function deepMerge(base: Value, patch: Value): Value {
  const out: Value = { ...base };
  for (const [k, v] of Object.entries(patch)) {
    out[k] = v && typeof v === 'object' && !Array.isArray(v) && base[k] && typeof base[k] === 'object'
      ? deepMerge(base[k] as Value, v as Value) : v;
  }
  return out;
}

const isEmpty = (v: unknown) => v == null || v === '' || (Array.isArray(v) && v.length === 0);
const optionsOf = (field: FormField): Option[] =>
  (field.options || []).map((o) => (typeof o === 'string' ? { value: o, label: o } : o)) as Option[];

const visible = (field: FormField, value: Value) =>
  !field.show_if || Object.entries(field.show_if).every(([path, allowed]) => allowed.includes(getPath(value, path) ?? null));

/** The sharing option the record currently matches (first whose `match` holds). */
function sharingValue(field: FormField, value: Value): Option | undefined {
  return optionsOf(field).find((o) => Object.entries(o.match || {}).every(([path, allowed]) => allowed.includes(getPath(value, path))));
}

/** Required, visible fields still empty: {path: "Name is required."} (checked before saving). */
export function missingRequired(spec: FormSpec, value: Value): Record<string, string> {
  const out: Record<string, string> = {};
  for (const section of spec.sections) {
    for (const field of section.fields) {
      if (!field.required || !visible(field, value) || field.kind === 'switch' || field.kind === 'rows') continue;
      const empty = field.kind === 'sharing' ? !sharingValue(field, value) : isEmpty(getPath(value, field.path));
      if (empty) out[field.path] = `${field.label} is required.`;
      else if (field.min_length && String(getPath(value, field.path) || '').trim().length < field.min_length) {
        out[field.path] = `${field.label}: at least ${field.min_length} characters.`;
      }
    }
  }
  return out;
}

/** Every field of the spec by path (rows' inner fields excluded): for labels elsewhere (request review). */
export function fieldsByPath(spec: FormSpec): Record<string, FormField> {
  const out: Record<string, FormField> = {};
  for (const section of spec.sections) for (const field of section.fields) out[field.path] = field;
  return out;
}

// ------------------------------------------------------------------ showing a value in words

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export function readableDate(text: string): string {
  const m = /^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?$/.exec(text);
  if (!m) return text;
  const [, y, mo, d] = m;
  return d ? `${Number(d)} ${MONTHS[Number(mo) - 1]} ${y}` : mo ? `${MONTHS[Number(mo) - 1]} ${y}` : y;
}

export function displayValue(field: FormField, raw: unknown): ReactNode {
  if (field.kind === 'switch') return raw ? 'Yes' : 'No';
  if (isEmpty(raw)) return null;
  const options = optionsOf(field);
  const label = (v: unknown) => options.find((o) => o.value === v)?.label ?? String(v);
  switch (field.kind) {
    case 'choice': return label(raw);
    case 'date': return readableDate(String(raw));
    case 'number': return typeof raw === 'number' ? raw.toLocaleString() : String(raw);
    case 'tags':
    case 'links':
      return <span className="kn-pv-tags">{(raw as unknown[]).map((v) => <span key={String(v)} className="kn-pv-tag">{label(v)}</span>)}</span>;
    case 'group': {
      const parts = (field.fields || []).map((f) => displayValue(f, getPath(raw, f.path.split('.').pop() || ''))).filter(Boolean);
      return parts.length ? <span>{parts.map((p, i) => <span key={i}>{i ? ' ' : ''}{p}</span>)}</span> : null;
    }
    case 'rows': {
      const rows = (raw as Value[]).filter((r) => r && !r.archived);
      const cols = (field.fields || []).filter((f) => rows.some((r) => !isEmpty(r[f.path.split('.').pop() || ''])));
      return rows.length ? (
        <table className="kn-pv-rows">
          <thead><tr>{cols.map((c) => <th key={c.path}>{c.label}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => (
            <tr key={i}>{cols.map((c) => <td key={c.path}>{displayValue(c, r[c.path.split('.').pop() || '']) ?? '—'}</td>)}</tr>
          ))}</tbody>
        </table>
      ) : null;
    }
    default: return String(raw);
  }
}

/** The read-only view of a record: each section's filled-in fields, in words. */
export function RecordPreview({ spec, value }: { spec: FormSpec; value: Value }) {
  return (
    <div className="kn-pv">
      {spec.sections.map((section) => {
        const items = section.fields
          .filter((f) => visible(f, value))
          .map((f) => ({ field: f, shown: f.kind === 'sharing' ? sharingValue(f, value)?.label : displayValue(f, getPath(value, f.path)) }))
          .filter((i) => i.shown != null && i.shown !== '');
        if (!items.length) return null;
        return (
          <section key={section.title} className="kn-pv-section">
            <h4>{section.title}</h4>
            <dl className="kn-pv-grid">
              {items.map(({ field, shown }) => (
                <div key={field.path} className={`kn-pv-item ${['longtext', 'rows', 'tags', 'links'].includes(field.kind) ? 'wide' : ''}`}>
                  {!(items.length === 1 && field.label === section.title) && <dt>{field.label}</dt>}
                  <dd>{shown}</dd>
                </div>
              ))}
            </dl>
          </section>
        );
      })}
    </div>
  );
}

// ------------------------------------------------------------------ the form

interface FormProps {
  spec: FormSpec;
  value: Value;
  onChange: (next: Value) => void;
  errors?: Record<string, string>;
}

export function KnowledgeForm({ spec, value, onChange, errors = {} }: FormProps) {
  return (
    <div className="kn-form-sections">
      {spec.sections.map((section) => {
        const fields = section.fields.filter((f) => visible(f, value));
        if (!fields.length) return null;
        const body = (
          <div className="kn-form">
            {fields.map((field) => (
              <Field key={field.path} value={value} errors={errors}
                // a section holding one field already names it ("Offices"): no second label
                field={section.fields.length === 1 && field.label === section.title ? { ...field, label: '' } : field}
                onChange={(next) => onChange(field.kind === 'sharing' ? next as Value : setPath(value, field.path, next))} />
            ))}
          </div>
        );
        const hasError = fields.some((f) => errors[f.path]);
        return section.collapsed ? (
          <details key={section.title} className="kn-more" open={hasError || undefined}>
            <summary><FiChevronDown size={13} /> {section.title}</summary>
            {body}
          </details>
        ) : (
          <section key={section.title} className="kn-form-section">
            <h4>{section.title}</h4>
            {body}
          </section>
        );
      })}
    </div>
  );
}

function Field({ field, value, errors, onChange }: { field: FormField; value: Value; errors: Record<string, string>; onChange: (v: unknown) => void }) {
  const raw = getPath(value, field.path);
  const error = errors[field.path];
  const wide = ['longtext', 'tags', 'links', 'rows', 'group', 'sharing'].includes(field.kind);
  const label = field.label ? (
    <span className="kn-field-label">
      {field.label}{field.required && field.kind !== 'switch' && <span className="kn-required" aria-hidden="true"> *</span>}
    </span>
  ) : null;
  const help = field.help ? <span className="kn-field-help">{field.help}</span> : null;
  const err = error ? <span className="kn-field-error" role="alert">{error}</span> : null;

  if (field.kind === 'switch') {
    return (
      <label className={`kn-field kn-switch-field ${error ? 'has-error' : ''}`}>
        <span className="kn-switch">
          <input type="checkbox" checked={Boolean(raw)} onChange={(e) => onChange(e.target.checked)} />
          <span className="kn-switch-track" aria-hidden="true" />
        </span>
        <span className="kn-switch-text">{label}{help}</span>
        {err}
      </label>
    );
  }
  if (field.kind === 'sharing') {
    const current = sharingValue(field, value);
    return (
      <div className={`kn-field kn-field-wide ${error ? 'has-error' : ''}`} role="radiogroup" aria-label={field.label}>
        {label}
        <div className="kn-radio-cards">
          {optionsOf(field).map((o) => (
            <button key={String(o.value)} type="button" role="radio" aria-checked={current?.value === o.value}
              className={`kn-radio-card ${current?.value === o.value ? 'active' : ''}`}
              onClick={() => onChange(deepMerge(value, o.set || {}))}>
              <strong>{o.label}</strong>
              {o.help && <span>{o.help}</span>}
            </button>
          ))}
        </div>
        {err}
      </div>
    );
  }

  let input: ReactNode;
  switch (field.kind) {
    case 'choice':
      input = (
        <select className="kn-input" value={raw == null ? '' : String(raw)}
          onChange={(e) => onChange(e.target.value === '' ? null : optionsOf(field).find((o) => String(o.value) === e.target.value)?.value)}>
          <option value="">{field.required ? 'Choose…' : '—'}</option>
          {optionsOf(field).map((o) => <option key={String(o.value)} value={String(o.value)}>{o.label}</option>)}
        </select>
      );
      break;
    case 'number':
      input = (
        <input className="kn-input" type="number" inputMode="decimal" step={field.integer ? 1 : 'any'}
          value={raw == null ? '' : String(raw)}
          onChange={(e) => onChange(e.target.value === '' ? null : Number(e.target.value))} />
      );
      break;
    case 'date':
      input = <DateInput value={raw == null ? '' : String(raw)} onChange={onChange} />;
      break;
    case 'currency':
      input = (
        <>
          <input className="kn-input kn-input-short" list={`cur-${field.path}`} maxLength={3} placeholder="PKR"
            value={raw == null ? '' : String(raw)} onChange={(e) => onChange(e.target.value.toUpperCase() || null)} />
          <datalist id={`cur-${field.path}`}>{optionsOf(field).map((o) => <option key={String(o.value)} value={String(o.value)} />)}</datalist>
        </>
      );
      break;
    case 'tags':
      input = <TagInput value={Array.isArray(raw) ? raw.map(String) : []} onChange={onChange} />;
      break;
    case 'links':
      input = <LinkPicker options={optionsOf(field)} value={Array.isArray(raw) ? raw.map(String) : []} onChange={onChange} />;
      break;
    case 'rows':
      input = <RowsInput field={field} value={Array.isArray(raw) ? (raw as Value[]) : []} onChange={onChange} />;
      break;
    case 'group':
      input = <GroupInput field={field} value={(raw as Value | null) || null} onChange={onChange} />;
      break;
    case 'longtext':
      input = <textarea className="kn-input" rows={3} value={raw == null ? '' : String(raw)} onChange={(e) => onChange(e.target.value || null)} />;
      break;
    default:
      input = <input className="kn-input" value={raw == null ? '' : String(raw)} onChange={(e) => onChange(e.target.value || null)} />;
  }
  // a <label> focuses its single input; composite inputs (several controls) sit in a plain block instead
  const Wrapper = ['tags', 'links', 'rows', 'group'].includes(field.kind) ? 'div' : 'label';
  return (
    <Wrapper className={`kn-field ${wide ? 'kn-field-wide' : ''} ${error ? 'has-error' : ''}`}>
      {label}
      {input}
      {help}
      {err}
    </Wrapper>
  );
}

/** A date where a month (or a year) is enough: certificates often state only "valid till Feb 2027". */
function DateInput({ value, onChange }: { value: string; onChange: (v: string | null) => void }) {
  const [monthOnly, setMonthOnly] = useState(/^\d{4}-\d{2}$/.test(value));
  return (
    <span className="kn-date">
      {monthOnly ? (
        <input className="kn-input" type="month" value={value.slice(0, 7)} onChange={(e) => onChange(e.target.value || null)} />
      ) : (
        <input className="kn-input" type="date" value={/^\d{4}-\d{2}-\d{2}$/.test(value) ? value : ''}
          onChange={(e) => onChange(e.target.value || null)} />
      )}
      <button type="button" className="kn-link kn-date-toggle" onClick={() => {
        setMonthOnly((m) => !m);
        if (!monthOnly && value) onChange(value.slice(0, 7));
      }}>
        {monthOnly ? 'Exact date' : 'Month only'}
      </button>
    </span>
  );
}

function TagInput({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const [text, setText] = useState('');
  const add = () => {
    const items = text.split(',').map((t) => t.trim()).filter((t) => t && !value.includes(t));
    if (items.length) onChange([...value, ...items]);
    setText('');
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); add(); }
    else if (e.key === 'Backspace' && !text && value.length) onChange(value.slice(0, -1));
  };
  return (
    <span className="kn-tags">
      {value.map((t) => (
        <span key={t} className="kn-tag-chip">{t}
          <button type="button" aria-label={`Remove ${t}`} onClick={() => onChange(value.filter((v) => v !== t))}><FiX size={11} /></button>
        </span>
      ))}
      <input value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKey} onBlur={add}
        placeholder={value.length ? '' : 'Type and press Enter'} />
    </span>
  );
}

/** Other records picked by name (stored as their ids). */
function LinkPicker({ options, value, onChange }: { options: Option[]; value: string[]; onChange: (v: string[]) => void }) {
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const labelOf = (id: string) => options.find((o) => String(o.value) === id)?.label || id;
  const matches = useMemo(() => options.filter((o) => !value.includes(String(o.value))
    && o.label.toLowerCase().includes(query.toLowerCase())).slice(0, 30), [options, value, query]);
  return (
    <span className="kn-links">
      <span className="kn-tags">
        {value.map((id) => (
          <span key={id} className="kn-tag-chip">{labelOf(id)}
            <button type="button" aria-label={`Remove ${labelOf(id)}`} onClick={() => onChange(value.filter((v) => v !== id))}><FiX size={11} /></button>
          </span>
        ))}
        <span className="kn-links-search">
          <FiSearch size={12} />
          <input value={query} placeholder={options.length ? 'Search and pick…' : 'Nothing to pick yet'}
            onChange={(e) => { setQuery(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)}
            onKeyDown={(e) => {
              if (e.key === 'Escape' && open) { e.nativeEvent.stopPropagation(); setOpen(false); } // closes the list, not the panel
              if (e.key === 'Enter') { e.preventDefault(); if (matches[0]) { onChange([...value, String(matches[0].value)]); setQuery(''); } }
            }}
            onBlur={() => window.setTimeout(() => setOpen(false), 150)} />
        </span>
      </span>
      {open && matches.length > 0 && (
        <ul className="kn-links-menu" role="listbox">
          {matches.map((o) => (
            <li key={String(o.value)}>
              <button type="button" onMouseDown={(e) => e.preventDefault()}
                onClick={() => { onChange([...value, String(o.value)]); setQuery(''); }}>{o.label}</button>
            </li>
          ))}
        </ul>
      )}
    </span>
  );
}

/** A list of small records (offices, shareholders, staff per year): one row each, Add and Remove. */
function RowsInput({ field, value, onChange }: { field: FormField; value: Value[]; onChange: (v: Value[]) => void }) {
  const fields = field.fields || [];
  const key = (f: FormField) => f.path.split('.').pop() || f.path;
  const rows = value.map((row, i) => ({ row, i })).filter(({ row }) => !row?.archived);
  return (
    <span className="kn-rows">
      {rows.map(({ row, i }) => (
        <span key={i} className="kn-row">
          <span className="kn-row-fields">
            {fields.map((f) => (
              <Field key={f.path} field={{ ...f, path: key(f), help: undefined }} value={row} errors={{}}
                onChange={(v) => onChange(value.map((r, j) => (j === i ? { ...r, [key(f)]: v } : r)))} />
            ))}
          </span>
          <button type="button" className="kn-icon-btn" aria-label={`Remove this ${field.item || 'item'}`}
            onClick={() => onChange(value.filter((_, j) => j !== i))}><FiTrash2 size={13} /></button>
        </span>
      ))}
      <button type="button" className="kn-add-row" onClick={() => onChange([...value, {}])}>
        <FiPlus size={13} /> Add {field.item || 'item'}
      </button>
    </span>
  );
}

/** A small group of fields stored together (paid-up capital: amount + currency); empty means none. */
function GroupInput({ field, value, onChange }: { field: FormField; value: Value | null; onChange: (v: Value | null) => void }) {
  const current = value || {};
  const key = (f: FormField) => f.path.split('.').pop() || f.path;
  return (
    <span className="kn-group">
      {(field.fields || []).map((f) => (
        <Field key={f.path} field={{ ...f, path: key(f), required: false }} value={current} errors={{}}
          onChange={(v) => {
            const next = { ...current, [key(f)]: v };
            onChange(Object.values(next).every(isEmpty) && field.nullable ? null : next);
          }} />
      ))}
    </span>
  );
}
