import config from '../shared/config/config';
import { gatewayRequest, GatewayError } from './gatewayClient';

export interface TemplateFileEntry {
  filename: string;
  extension: string;
  size_bytes: number;
  modified_at: string;
}

export interface BrandingConfig {
  template_path?: string;
  company_name?: string;
  primary_color_hex?: string;
  accent_color_hex?: string;
  font_family?: string;
  body_font_size_pt?: number;
  include_cover_page?: boolean;
}

export interface TemplatesResponse {
  templates: TemplateFileEntry[];
  branding: BrandingConfig;
  export: Record<string, any>;
}

export async function fetchTemplatesAndBranding(): Promise<TemplatesResponse> {
  const res = await gatewayRequest<TemplatesResponse>('/templates', { timeoutMs: 15000 });
  return res.data;
}

export async function uploadWordTemplate(file: File): Promise<{ filename: string; size_bytes: number }> {
  const form = new FormData();
  form.append('file', file);
  const resp = await fetch(`${config.apiBaseUrl}/templates/upload`, {
    method: 'POST',
    body: form,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new GatewayError(resp.status, data, data?.error || 'Template upload failed');
  }
  return data;
}

export async function updateBrandingConfig(branding: BrandingConfig): Promise<BrandingConfig> {
  const res = await gatewayRequest<{ branding: BrandingConfig }>('/templates/branding', {
    method: 'PUT',
    body: branding,
    timeoutMs: 15000,
  });
  return res.data.branding;
}
