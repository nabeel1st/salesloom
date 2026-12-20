import { useEffect, useRef, useState } from 'react';
import {
  FiAlertCircle,
  FiCheckCircle,
  FiFile,
  FiLayout,
  FiSave,
  FiUploadCloud,
} from 'react-icons/fi';
import { DEFAULT_PAGE_SIZE, Pagination, slicePage } from '../../shared/ui/Pagination';
import {
  fetchTemplatesAndBranding,
  updateBrandingConfig,
  uploadWordTemplate,
  type BrandingConfig,
  type TemplateFileEntry,
} from '../../api/templatesApi';

export function TemplatesView() {
  const [templates, setTemplates] = useState<TemplateFileEntry[]>([]);
  const [branding, setBranding] = useState<BrandingConfig>({
    company_name: 'Your Company Name',
    primary_color_hex: '1B365D',
    accent_color_hex: '2B6CB0',
    font_family: 'Calibri',
    body_font_size_pt: 11,
    include_cover_page: true,
    template_path: 'company_data/templates/master_template.docx',
  });
  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadData = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const data = await fetchTemplatesAndBranding();
      setTemplates(data.templates || []);
      if (data.branding) {
        setBranding((prev) => ({ ...prev, ...data.branding }));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load templates and branding');
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    void loadData();
  }, []);

  const handleTemplateUpload = async (file: File | undefined) => {
    if (!file) return;
    setError(null);
    setStatusMsg(null);
    try {
      const res = await uploadWordTemplate(file);
      setStatusMsg(`Uploaded Word template "${res.filename}" (${(res.size_bytes / 1024).toFixed(1)} KB).`);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Template upload failed');
    }
  };

  const handleSaveBranding = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSaving(true);
    setError(null);
    setStatusMsg(null);
    try {
      const updated = await updateBrandingConfig(branding);
      setBranding(updated);
      setStatusMsg('Saved Word branding and formatting settings.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save branding');
    } finally {
      setIsSaving(false);
    }
  };

  const primaryHex = `#${(branding.primary_color_hex || '1B365D').replace('#', '').padEnd(6, '0').slice(0, 6)}`;
  const accentHex = `#${(branding.accent_color_hex || '2B6CB0').replace('#', '').padEnd(6, '0').slice(0, 6)}`;

  return (
    <div className="artifacts-page-container" style={{ overflowY: 'auto' }}>
      <header className="artifacts-header">
        <div className="artifacts-header-top">
          <div className="artifacts-title-group">
            <div className="artifacts-icon-badge">
              <FiLayout />
            </div>
            <div className="artifacts-title-text">
              <h2>Templates &amp; Branding</h2>
              <p className="artifacts-subtitle">
                Configure your corporate Word template and typography used when exporting dual <code>.docx</code> proposals.
              </p>
            </div>
          </div>

          <div className="artifacts-header-controls">
            <input
              ref={fileInputRef}
              type="file"
              accept=".docx"
              style={{ display: 'none' }}
              onChange={(e) => void handleTemplateUpload(e.target.files?.[0])}
            />
            <button
              type="button"
              className="settings-btn settings-btn-primary"
              style={{ height: 34, fontSize: 12.5 }}
              onClick={() => fileInputRef.current?.click()}
            >
              <FiUploadCloud size={14} />
              <span>Upload .docx Template</span>
            </button>
          </div>
        </div>
      </header>

      <div style={{ padding: '18px 24px', display: 'flex', flexDirection: 'column', gap: '16px', maxWidth: '1240px', width: '100%' }}>
        {error && (
          <div role="alert" style={{ padding: '10px 14px', borderRadius: '8px', background: 'var(--danger-bg)', border: '1px solid var(--danger-border)', color: 'var(--danger)', fontSize: '12.5px', display: 'flex', alignItems: 'center', gap: '8px' }}>
            <FiAlertCircle size={15} />
            <span>{error}</span>
          </div>
        )}

        {statusMsg && (
          <div style={{ padding: '10px 14px', borderRadius: '8px', background: 'var(--success-bg)', border: '1px solid var(--success-border)', color: 'var(--success)', fontSize: '12.5px', display: 'flex', alignItems: 'center', gap: '8px' }}>
            <FiCheckCircle size={15} />
            <span>{statusMsg}</span>
          </div>
        )}

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', gap: '16px', alignItems: 'start' }}>
          {/* Templates List */}
          <section className="surface-section-card">
            <strong className="surface-card-title">Corporate Word Templates</strong>
            <p className="surface-muted-copy">
              Place <code>master_template.docx</code> here to apply company headers, footers, and cover page styling automatically.
            </p>
            {isLoading ? (
              <p className="surface-muted-copy">Loading templates…</p>
            ) : templates.length === 0 ? (
              <p className="surface-empty-box">
                No custom <code>.docx</code> templates uploaded yet. Built-in fallback styling will be used.
              </p>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                {slicePage(templates, page, DEFAULT_PAGE_SIZE).pageItems.map((t) => {
                  const isMaster = t.filename.toLowerCase() === 'master_template.docx';
                  return (
                    <div
                      key={t.filename}
                      className={`surface-list-row ${isMaster ? 'is-accent' : ''}`}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', color: 'var(--text-primary)', fontWeight: 600 }}>
                        <FiFile size={13} style={{ color: isMaster ? 'var(--accent)' : 'var(--text-muted)' }} />
                        <span>{t.filename}</span>
                        {isMaster && (
                          <span className="surface-tag-accent">
                            Active Default
                          </span>
                        )}
                      </div>
                      <span className="surface-row-meta">{(t.size_bytes / 1024).toFixed(1)} KB</span>
                    </div>
                  );
                })}
                <Pagination
                  page={slicePage(templates, page, DEFAULT_PAGE_SIZE).safePage}
                  pageSize={DEFAULT_PAGE_SIZE}
                  totalItems={templates.length}
                  onPageChange={setPage}
                  compact
                  hideOnSinglePage
                />
              </div>
            )}
          </section>

          {/* Branding Settings Form */}
          <form onSubmit={handleSaveBranding} className="surface-section-card">
            <div>
              <strong className="surface-card-title">Proposal Styling &amp; Cover Page</strong>
              <p className="surface-muted-copy" style={{ marginTop: '4px' }}>
                Applied to every exported proposal document (technical, financial or single proposal).
              </p>
            </div>

            <div className="settings-form-group" style={{ margin: 0 }}>
              <label className="settings-label" htmlFor="brandCompanyName">Company Name</label>
              <input
                id="brandCompanyName"
                type="text"
                className="settings-input"
                value={branding.company_name || ''}
                onChange={(e) => setBranding({ ...branding, company_name: e.target.value })}
              />
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
              <div className="settings-form-group" style={{ margin: 0 }}>
                <label className="settings-label" htmlFor="brandPrimaryHex">Primary Color</label>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <input
                    type="color"
                    aria-label="Pick primary color"
                    value={primaryHex}
                    onChange={(e) => setBranding({ ...branding, primary_color_hex: e.target.value.replace('#', '').toUpperCase() })}
                    style={{ width: '36px', height: '34px', padding: 0, border: '1px solid var(--border-strong)', borderRadius: '6px', cursor: 'pointer' }}
                  />
                  <input
                    id="brandPrimaryHex"
                    type="text"
                    className="settings-input"
                    maxLength={6}
                    value={branding.primary_color_hex || ''}
                    onChange={(e) => setBranding({ ...branding, primary_color_hex: e.target.value.replace('#', '').toUpperCase() })}
                  />
                </div>
              </div>

              <div className="settings-form-group" style={{ margin: 0 }}>
                <label className="settings-label" htmlFor="brandAccentHex">Accent Color</label>
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                  <input
                    type="color"
                    aria-label="Pick accent color"
                    value={accentHex}
                    onChange={(e) => setBranding({ ...branding, accent_color_hex: e.target.value.replace('#', '').toUpperCase() })}
                    style={{ width: '36px', height: '34px', padding: 0, border: '1px solid var(--border-strong)', borderRadius: '6px', cursor: 'pointer' }}
                  />
                  <input
                    id="brandAccentHex"
                    type="text"
                    className="settings-input"
                    maxLength={6}
                    value={branding.accent_color_hex || ''}
                    onChange={(e) => setBranding({ ...branding, accent_color_hex: e.target.value.replace('#', '').toUpperCase() })}
                  />
                </div>
              </div>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
              <div className="settings-form-group" style={{ margin: 0 }}>
                <label className="settings-label" htmlFor="brandFont">Font Family</label>
                <input
                  id="brandFont"
                  type="text"
                  className="settings-input"
                  value={branding.font_family || 'Calibri'}
                  onChange={(e) => setBranding({ ...branding, font_family: e.target.value })}
                />
              </div>

              <div className="settings-form-group" style={{ margin: 0 }}>
                <label className="settings-label" htmlFor="brandFontSize">Body Font Size (pt)</label>
                <input
                  id="brandFontSize"
                  type="number"
                  className="settings-input"
                  min={8}
                  max={18}
                  value={branding.body_font_size_pt ?? 11}
                  onChange={(e) => setBranding({ ...branding, body_font_size_pt: Number(e.target.value) })}
                />
              </div>
            </div>

            <label style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '12.5px', color: 'var(--text-secondary)', cursor: 'pointer' }}>
              <input
                type="checkbox"
                checked={Boolean(branding.include_cover_page)}
                onChange={(e) => setBranding({ ...branding, include_cover_page: e.target.checked })}
              />
              <span>Include corporate cover page on exported proposals</span>
            </label>

            <button type="submit" className="settings-btn settings-btn-primary" style={{ alignSelf: 'flex-start' }} disabled={isSaving}>
              <FiSave size={13} />
              <span>{isSaving ? 'Saving…' : 'Save Branding Settings'}</span>
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
