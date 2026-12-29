import { useCallback, useEffect, useMemo, useState } from 'react';
import { FiChevronRight, FiFileText, FiLock, FiPlus } from 'react-icons/fi';
import {
  fetchCategory,
  knowledgeErrorText,
  type CategoryView,
  type LibraryOverview,
  type LibraryRecord,
} from '../../api/knowledgeApi';
import { DEFAULT_PAGE_SIZE, FilterBar, Pagination, SearchField, Table, slicePage } from '../../shared/ui/data';
import { readableDate } from '../../shared/utils/formatting';
import { RecordPanel } from './RecordPanel';

import { Button, SegmentedControl } from '../../shared/ui/primitives';
import { Alert, EmptyState, LoadingState } from '../../shared/ui/feedback';
/** The Library: categories grouped on the left (a number only where something needs attention), the selected
 *  category's records on the right. Only what can cost a bid is coloured; missing proof is a quiet filter. */

type Filter = 'all' | 'attention' | 'missing' | 'archived';

const needsAttention = (r: LibraryRecord) => r.tone === 'danger' || r.tone === 'warning';
const missesProof = (r: LibraryRecord) => r.flags.some((f) => f.tone === 'info');
/** "Completion certificate" -> "completion certificate"; an acronym ("CV") stays. */
const lowerFirst = (s: string) => (s.split(' ')[0] === s.split(' ')[0].toUpperCase() ? s : s.charAt(0).toLowerCase() + s.slice(1));

interface Props {
  overview: LibraryOverview;
  selected: string;
  onSelect: (id: string) => void;
  /** Bumped by the page after a change elsewhere (publish, discard), so the table reloads. */
  refreshKey: number;
  onChanged: (message: string) => void;
}

export function KnowledgeLibrary({ overview, selected, onSelect, refreshKey, onChanged }: Props) {
  const [view, setView] = useState<CategoryView | null>(null);
  const [error, setError] = useState('');
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState<Filter>('all');
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<LibraryRecord | null | undefined>(undefined); // undefined = closed, null = new

  const load = useCallback(async () => {
    try {
      setView(await fetchCategory(selected));
      setError('');
    } catch (err) {
      setError(knowledgeErrorText(err));
    }
  }, [selected]);

  useEffect(() => {
    setView(null);
    setSearch('');
    setFilter('all');
    setPage(1);
    void load();
  }, [load]);

  useEffect(() => { if (refreshKey) void load(); }, [refreshKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const groups = useMemo(() => {
    const out: Array<{ name: string; items: LibraryOverview['categories'] }> = [];
    for (const c of overview.categories) {
      const group = out.find((g) => g.name === c.group) || out[out.push({ name: c.group, items: [] }) - 1];
      group.items.push(c);
    }
    return out;
  }, [overview.categories]);

  const records = view?.records || [];
  const live = records.filter((r) => !r.archived);
  const counts: Record<Filter, number> = {
    all: live.length,
    attention: live.filter(needsAttention).length,
    missing: live.filter(missesProof).length,
    archived: records.length - live.length,
  };
  const filters = (['all', 'attention', 'missing', 'archived'] as Filter[]).filter((f) => f === 'all' || counts[f] > 0 || f === filter);
  const shown = records.filter((r) => {
    if (filter === 'archived' ? !r.archived : r.archived) return false;
    if (filter === 'attention' && !needsAttention(r)) return false;
    if (filter === 'missing' && !missesProof(r)) return false;
    const haystack = `${r.title} ${r.subtitle} ${r.columns.map((c) => c.value).join(' ')}`.toLowerCase();
    return !search || haystack.includes(search.toLowerCase());
  });
  const { pageItems, safePage } = slicePage(shown, page, DEFAULT_PAGE_SIZE);
  const category = view?.category;
  const single = Boolean(category?.single);
  const hasProof = Boolean(category?.proof?.length) || records.some((r) => r.evidence.length);
  const nextDeadline = overview.tenders.map((t) => t.deadline).sort()[0];
  const filterLabel: Record<Filter, string> = {
    all: 'All', attention: 'Needs attention', missing: `No ${lowerFirst(category?.proof_label || 'proof')}`, archived: 'Archived',
  };

  return (
    <div className="kn-library">
      <nav className="kn-cats" aria-label="Categories">
        {groups.map((g) => (
          <div key={g.name} className="kn-cat-group">
            <span className="kn-cat-group-label">
              {g.name}
              {g.items.every((c) => c.restricted) && <FiLock size={11} aria-label="Restricted" />}
            </span>
            {g.items.map((c) => {
              const flagged = c.attention + c.issues;
              return (
                <button key={c.id} type="button" className={`kn-cat ${c.id === selected ? 'active' : ''}`} onClick={() => onSelect(c.id)}>
                  <span className="kn-cat-label">{c.label}</span>
                  {flagged > 0
                    ? <span className="kn-cat-flag" title={`${flagged} need attention`}>{flagged}</span>
                    : <span className="kn-cat-count">{c.count}</span>}
                </button>
              );
            })}
          </div>
        ))}
      </nav>

      <section className="wf-workspace-panel kn-records">
        <header className="kn-records-head">
          <div className="kn-records-titles">
            <h3>
              {category?.label || overview.categories.find((c) => c.id === selected)?.label}
              {category?.restricted && <span className="kn-tag"><FiLock size={11} /> Internal only</span>}
            </h3>
            {category?.description && <p>{category.description}</p>}
          </div>
          {view && !single && (
            <Button variant="primary" icon={<FiPlus size={13} />} onClick={() => setEditing(null)}>Add</Button>
          )}
        </header>

        {view?.issues.map((text) => (
          <Alert key={text} tone="warning">{text}</Alert>
        ))}
        {category?.expiry && nextDeadline && (
          <p className="kn-hint">
            Flagged when it expires within {overview.expiry_warning_days} days or before an open tender's deadline
            (next: {readableDate(nextDeadline)}).
          </p>
        )}

        {!single && records.length > 0 && (
          <FilterBar className="kn-toolbar">
            <SearchField label={`Search ${category?.label.toLowerCase() || 'records'}`} value={search}
              onChange={(v) => { setSearch(v); setPage(1); }} />
            {filters.length > 1 && (
              <SegmentedControl label="Filter records" size="sm" value={filter}
                onChange={(f) => { setFilter(f); setPage(1); }}
                options={filters.map((f) => ({ value: f, label: filterLabel[f], count: counts[f] }))} />
            )}
          </FilterBar>
        )}

        {error && <Alert tone="danger">{error}</Alert>}

        {!view ? (
          <LoadingState label="Loading records" rows={4} />
        ) : shown.length === 0 ? (
          (records.length === 0
            ? <EmptyState compact title="No records yet">Use Add to create the first one.</EmptyState>
            : <EmptyState compact title="No records match">Try another search or filter.</EmptyState>)
        ) : (
          <div className="kn-table-wrap">
           <Table label={category?.label || 'Records'}>
            <table className="ui-table kn-table">
              <thead>
                <tr>
                  <th>{single ? 'Record' : 'Name'}</th>
                  {shown[0].columns.map((c) => <th key={c.label}>{c.label}</th>)}
                  {hasProof && <th>Files</th>}
                  <th>Status</th>
                  <th aria-label="Open" />
                </tr>
              </thead>
              <tbody>
                {pageItems.map((r) => (
                  <tr key={r.pointer} className={r.archived ? 'is-archived' : ''} onClick={() => setEditing(r)}>
                    <td>
                      <div className="kn-cell-main">
                        <Button variant="link" className="kn-row-open" onClick={(e) => { e.stopPropagation(); setEditing(r); }}>
                          {r.title || '(untitled)'}
                        </Button>
                        {r.subtitle && <span className="kn-muted">{r.subtitle}</span>}
                      </div>
                    </td>
                    {r.columns.map((c) => <td key={c.label} className="kn-cell">{c.value || <span className="kn-faint">—</span>}</td>)}
                    {hasProof && (
                      <td className="kn-cell">
                        {r.evidence.length
                          ? <span className="kn-docs-count"><FiFileText size={12} /> {r.evidence.length}</span>
                          : <span className="kn-faint">None</span>}
                      </td>
                    )}
                    <td className="kn-cell"><StatusCell record={r} /></td>
                    <td className="kn-cell kn-cell-go"><FiChevronRight size={15} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
           </Table>
            <Pagination page={safePage} pageSize={DEFAULT_PAGE_SIZE} totalItems={shown.length} onPageChange={setPage} hideOnSinglePage />
          </div>
        )}
      </section>

      {view && editing !== undefined && (
        <RecordPanel
          key={editing?.pointer || 'new'}
          view={view}
          record={editing}
          onClose={() => setEditing(undefined)}
          onSaved={(message) => {
            setEditing(undefined);
            void load();
            onChanged(message);
          }}
        />
      )}
    </div>
  );
}

/** Colour only for what needs attention; everything else is plain text. */
function StatusCell({ record }: { record: LibraryRecord }) {
  const title = record.flags.map((f) => f.text).join(' · ') || undefined;
  return (
    <span className="kn-status">
      {record.tone === 'danger' || record.tone === 'warning'
        ? <span className={`kn-chip ${record.tone}`} title={title}>{record.status}</span>
        : <span className={`kn-status-text ${record.tone}`} title={title}>{record.status}</span>}
      {record.unpublished && <span className="kn-chip info">Draft</span>}
    </span>
  );
}
