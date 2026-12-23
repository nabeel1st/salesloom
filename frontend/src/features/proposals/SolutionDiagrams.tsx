import { useEffect, useState } from 'react';
import { FiDownload, FiExternalLink } from 'react-icons/fi';
import { saveDiagramImages, type Diagram, type DiagramTheme, type Section } from '../../api/proposalApi';

/**
 * The Solution Diagrams section's figures. The server stores each diagram as Mermaid; the browser draws it (mermaid.js,
 * loaded on first use) in the brand's house style, and `syncDiagramImages` uploads a PNG of every figure whose current
 * version has no image yet, which the Word export embeds. Nothing is rendered on the server.
 */

// The PNG is drawn at twice the diagram's own size (crisp in Word and PDF); the export reads that size back so a small
// diagram is not blown up to the full page width. Capped so a very wide drawing stays a reasonable file.
const PNG_SCALE = 2;
const PNG_MAX_WIDTH = 4000;

const tint = (hex: string, amount: number) =>
  '#' + [0, 2, 4].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16);
    return Math.round(c + (255 - c) * amount).toString(16).padStart(2, '0');
  }).join('');

let loaded: Promise<typeof import('mermaid').default> | null = null;
let themed = '';

/** mermaid.js with one clean look: white boxes, thin grey borders, brand navy titles, the accent only for timeline bars. */
async function mermaidFor(theme: DiagramTheme) {
  loaded ??= import('mermaid').then((m) => m.default);
  const mermaid = await loaded;
  const key = JSON.stringify(theme);
  if (themed !== key) {
    const font = `${theme.font}, 'Segoe UI', Arial, sans-serif`;
    mermaid.initialize({
      startOnLoad: false,
      securityLevel: 'strict',
      theme: 'base',
      fontFamily: font,
      htmlLabels: false, // plain SVG text, so the drawing can be copied into a PNG
      // Solid label patches (mermaid draws them half-transparent, so lines strike through the text) and a light Gantt grid.
      themeCSS: '.edgeLabel rect { opacity: 1 !important; fill: #FFFFFF !important; }'
        + ' .grid .tick line { stroke: #E5E7EB !important; } .grid path { stroke-width: 0 !important; }',
      flowchart: { htmlLabels: false, curve: 'basis', padding: 14, nodeSpacing: 44, rankSpacing: 56, useMaxWidth: false },
      gantt: { useWidth: 1200, barHeight: 24, barGap: 8, fontSize: 13, sectionFontSize: 13, leftPadding: 170, useMaxWidth: false },
      themeVariables: {
        fontFamily: font,
        fontSize: '15px',
        background: '#FFFFFF',
        primaryColor: '#FFFFFF',
        primaryTextColor: '#1F2937',
        primaryBorderColor: '#CBD5E1',
        secondaryColor: tint(theme.accent, 0.88),
        tertiaryColor: '#F8FAFC',
        lineColor: '#94A3B8',
        textColor: '#1F2937',
        clusterBkg: tint(theme.primary, 0.95),
        clusterBorder: tint(theme.primary, 0.8),
        titleColor: `#${theme.primary}`,
        edgeLabelBackground: '#FFFFFF',
        taskBkgColor: tint(theme.accent, 0.85),
        taskBorderColor: `#${theme.accent}`,
        taskTextColor: '#1F2937',
        taskTextOutsideColor: '#1F2937',
        activeTaskBkgColor: tint(theme.accent, 0.85),
        sectionBkgColor: '#F8FAFC',
        altSectionBkgColor: '#FFFFFF',
        sectionBkgColor2: '#F8FAFC',
        gridColor: '#E5E7EB',
        milestoneBkgColor: `#${theme.primary}`,
        milestoneBorderColor: `#${theme.primary}`,
      },
    });
    themed = key;
  }
  return mermaid;
}

let counter = 0;

/** The SVG of one diagram, or an error message when its Mermaid does not draw. */
export async function renderSvg(diagram: Diagram, theme: DiagramTheme): Promise<string> {
  const mermaid = await mermaidFor(theme);
  counter += 1;
  const { svg } = await mermaid.render(`mmd-${diagram.id}-${counter}`, diagram.mermaid);
  return svg;
}

/** A white-background PNG (data URL) of an SVG at PNG_SCALE times its own size. */
export async function svgToPng(svg: string): Promise<string> {
  const doc = new DOMParser().parseFromString(svg, 'image/svg+xml');
  const root = doc.documentElement;
  const box = (root.getAttribute('viewBox') || '').split(/[\s,]+/).map(Number);
  const [w, h] = box.length === 4 && box[2] > 0 ? [box[2], box[3]] : [1200, 800];
  root.setAttribute('width', String(w));
  root.setAttribute('height', String(h));
  root.removeAttribute('style'); // mermaid's max-width would shrink the image
  const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(root)], { type: 'image/svg+xml' }));
  try {
    const image = await new Promise<HTMLImageElement>((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => reject(new Error('The drawing could not be turned into an image.'));
      img.src = url;
    });
    const scale = Math.min(PNG_SCALE, PNG_MAX_WIDTH / w);
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(h * scale);
    const pen = canvas.getContext('2d');
    if (!pen) throw new Error('This browser cannot make images.');
    pen.fillStyle = '#FFFFFF';
    pen.fillRect(0, 0, canvas.width, canvas.height);
    pen.drawImage(image, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/png');
  } finally {
    URL.revokeObjectURL(url);
  }
}

const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err)).split('\n')[0].slice(0, 280);

/**
 * Draws every figure of the section whose current version has no image (or all with `force`) and uploads the images.
 * Returns the updated section, or the same one when nothing needed drawing.
 */
export async function syncDiagramImages(rfpId: string, section: Section, force = false): Promise<Section> {
  const theme = section.theme;
  const pending = (section.diagrams || []).filter((d) => force || (d.rendered_hash !== d.hash && !d.render_error));
  if (!theme || pending.length === 0) return section;
  const images: Record<string, string> = {};
  const errors: Record<string, string> = {};
  for (const diagram of pending) {
    try {
      images[diagram.id] = await svgToPng(await renderSvg(diagram, theme));
    } catch (err) {
      errors[diagram.id] = errorText(err);
    }
  }
  return saveDiagramImages(rfpId, section.id, images, errors);
}

/** Mermaid Live with this diagram open; the code travels in the link's #fragment, which the browser never sends. */
export function mermaidLiveUrl(code: string): string {
  const state = JSON.stringify({ code, mermaid: JSON.stringify({ theme: 'default' }), autoSync: true, updateDiagram: true });
  const bytes = new TextEncoder().encode(state);
  let binary = '';
  bytes.forEach((b) => { binary += String.fromCharCode(b); });
  return `https://mermaid.live/edit#base64:${btoa(binary)}`;
}

function downloadText(text: string, fileName: string) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(link.href);
}

/** Drawn figures, kept for the session (by diagram version and theme), so a figure shown once appears at once
 *  when its section or tab is opened again. */
const drawnCache = new Map<string, string>();
const cacheKey = (diagram: Diagram, theme?: DiagramTheme) =>
  theme ? `${diagram.id}:${diagram.hash}:${theme.primary}:${theme.accent}:${theme.font}` : '';

/** One figure: the drawing, its caption, and the Mermaid source to download or open in Mermaid Live. */
export function DiagramFigure({ diagram, theme }: { diagram: Diagram; theme?: DiagramTheme }) {
  const key = cacheKey(diagram, theme);
  const [svg, setSvg] = useState(() => drawnCache.get(key) || '');
  const [error, setError] = useState(diagram.render_error || '');

  useEffect(() => {
    let alive = true;
    const cached = drawnCache.get(key);
    setSvg(cached || '');
    setError('');
    if (!theme || cached) return undefined;
    renderSvg(diagram, theme)
      .then((out) => {
        drawnCache.set(key, out);
        if (alive) setSvg(out);
      })
      .catch((err) => { if (alive) setError(errorText(err)); });
    return () => { alive = false; };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <span className="pp-figure">
      {error ? (
        <span className="pp-figure-error">Figure {diagram.figure} does not draw: {error}. Rewrite this section to fix it.</span>
      ) : svg ? (
        // mermaid renders with securityLevel "strict" (no scripts, no links); the SVG is shown as an image, never as HTML.
        <img className="pp-figure-img" alt={`Figure ${diagram.figure}: ${diagram.title}`}
          src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`} />
      ) : (
        <span className="pp-muted">Drawing Figure {diagram.figure}…</span>
      )}
      <span className="pp-figure-caption">Figure {diagram.figure}: {diagram.title}</span>
      <span className="pp-figure-tools">
        <button type="button" className="wf-btn secondary" onClick={() => downloadText(diagram.mermaid, `${diagram.id}.mmd`)}>
          <FiDownload size={12} /><span>Mermaid source (.mmd)</span>
        </button>
        <a className="wf-btn secondary" href={mermaidLiveUrl(diagram.mermaid)} target="_blank" rel="noopener noreferrer">
          <FiExternalLink size={12} /><span>Open in Mermaid Live</span>
        </a>
        {diagram.rendered_hash !== diagram.hash && !error && <span className="pp-muted">image for Word pending</span>}
      </span>
    </span>
  );
}
