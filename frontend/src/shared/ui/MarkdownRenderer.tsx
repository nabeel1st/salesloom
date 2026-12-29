import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { useState, type ReactNode } from 'react';
import { FiCopy, FiCheck } from 'react-icons/fi';
import { Button } from './primitives';

interface MarkdownRendererProps {
  content: string;
  /** Replaces an image (e.g. a proposal figure drawn in the browser); return null to render the plain image. */
  renderImage?: (src: string, alt: string) => ReactNode | null;
  /** Replaces a link (e.g. a marker anchor drawn as a highlight); return null to render the plain link. */
  renderLink?: (href: string, children: ReactNode) => ReactNode | null;
}

function getTrafficLightClass(raw: ReactNode): string | null {
  if (typeof raw !== 'string' && typeof raw !== 'number') return null;
  const norm = String(raw).trim().toUpperCase();
  if (norm === 'GREEN' || norm === 'GO') return 'tl-badge tl-green';
  if (norm === 'YELLOW' || norm === 'CONDITIONAL GO' || norm === 'NEEDS VERIFICATION') return 'tl-badge tl-yellow';
  if (norm === 'RED' || norm === 'NO-GO' || norm === 'NO BID') return 'tl-badge tl-red';
  return null;
}

export function MarkdownRenderer({ content, renderImage, renderLink }: MarkdownRendererProps) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        img({ src, alt, ...props }) {
          const custom = renderImage?.(String(src || ''), String(alt || ''));
          return custom ?? <img src={src} alt={alt} {...props} />;
        },
        strong({ children, ...props }) {
          const tlClass = getTrafficLightClass(children);
          if (tlClass) {
            return (
              <span className={tlClass}>
                <span className="tl-dot" aria-hidden="true" />
                {String(children).trim().toUpperCase()}
              </span>
            );
          }
          return <strong {...props}>{children}</strong>;
        },
        td({ children, ...props }) {
          const tlClass = getTrafficLightClass(children);
          if (tlClass) {
            return (
              <td {...props}>
                <span className={tlClass}>
                  <span className="tl-dot" aria-hidden="true" />
                  {String(children).trim().toUpperCase()}
                </span>
              </td>
            );
          }
          return <td {...props}>{children}</td>;
        },
        blockquote({ children, ...props }) {
          const extractText = (node: ReactNode): string => {
            if (typeof node === 'string' || typeof node === 'number') return String(node);
            if (Array.isArray(node)) return node.map(extractText).join('');
            if (node && typeof node === 'object' && 'props' in node) {
              return extractText((node as { props?: { children?: ReactNode } }).props?.children);
            }
            return '';
          };
          const rawTxt = extractText(children).trim();
          const m = rawTxt.match(/^Recommendation:\s*(GO|CONDITIONAL GO|NO-GO)/i);
          if (m) {
            const verdict = m[1].toUpperCase();
            const tone = verdict === 'GO' ? 'tl-green' : verdict === 'NO-GO' ? 'tl-red' : 'tl-yellow';
            return (
              <blockquote className={`md-callout md-callout-verdict ${tone}`} {...props}>
                <span>Recommendation:</span>
                <span className={`tl-badge ${tone}`}>
                  <span className="tl-dot" aria-hidden="true" />
                  {verdict}
                </span>
              </blockquote>
            );
          }
          return (
            <blockquote className="md-callout" {...props}>
              {children}
            </blockquote>
          );
        },
        code({ className, children, ...props }) {
          const match = /language-(\w+)/.exec(className || '');
          const isInline = !match && !className;

          if (isInline) {
            return (
              <code className="inline-code" {...props}>
                {children}
              </code>
            );
          }

          return (
            <CodeBlock language={match?.[1] || 'text'}>
              {String(children).replace(/\n$/, '')}
            </CodeBlock>
          );
        },
        a({ href, children, ...props }) {
          const custom = renderLink?.(String(href || ''), children);
          if (custom) return custom;
          return (
            <a href={href} target="_blank" rel="noopener noreferrer" {...props}>
              {children}
            </a>
          );
        },
        table({ children }) {
          return (
            <div className="md-table-wrap">
              <table className="md-table">{children}</table>
            </div>
          );
        },
      }}
    >
      {content}
    </ReactMarkdown>
  );
}

function CodeBlock({ language, children }: { language: string; children: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(children);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch { /* clipboard unavailable */ }
  };

  return (
    <div className="code-block">
      <div className="code-block-header">
        <span className="code-block-lang">{language}</span>
        <Button variant="ghost" size="sm" onClick={handleCopy} aria-label={copied ? 'Copied' : 'Copy code'}
          icon={copied ? <FiCheck size={14} /> : <FiCopy size={14} />}>
          {copied ? 'Copied' : 'Copy'}
        </Button>
      </div>
      <pre>
        <code>{children}</code>
      </pre>
    </div>
  );
}
