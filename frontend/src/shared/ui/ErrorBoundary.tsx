import { Component, type ErrorInfo, type ReactNode } from 'react';
import { FiAlertTriangle, FiRefreshCw, FiRotateCcw } from 'react-icons/fi';
import './errorBoundary.css';

/**
 * Keeps one broken view from blanking the whole app: a rendering error (or a page's code failing to download, e.g.
 * after an update or a dropped connection) shows a short message with "Try again" and "Reload" in place of that view;
 * the sidebar and the other pages keep working. `resetKey` clears the error when it changes (the page switched).
 *
 *    <ErrorBoundary resetKey={activePage} label="This page">…</ErrorBoundary>
 */

interface Props {
  children: ReactNode;
  /** A value that, when changed, clears the error (e.g. the open page). */
  resetKey?: unknown;
  /** What failed, for the message ("This page", "The app"). */
  label?: string;
  /** Fill the whole window (the app-level boundary). */
  fullScreen?: boolean;
}

interface State { error: Error | null }

const isChunkError = (error: Error) =>
  /dynamically imported module|Importing a module script failed|Loading chunk|ChunkLoadError|Failed to fetch/i.test(
    `${error.name} ${error.message}`);

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('[ErrorBoundary]', error, info.componentStack);
  }

  componentDidUpdate(prev: Props): void {
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null });
  }

  render(): ReactNode {
    const { error } = this.state;
    if (!error) return this.props.children;
    const chunk = isChunkError(error);
    return (
      <div className={`eb ${this.props.fullScreen ? 'eb-full' : ''}`} role="alert">
        <span className="eb-icon"><FiAlertTriangle size={20} /></span>
        <strong className="eb-title">
          {chunk ? `${this.props.label || 'This page'} could not be loaded` : `${this.props.label || 'This page'} ran into a problem`}
        </strong>
        <p className="eb-text">
          {chunk
            ? 'The app was probably updated, or the connection dropped. Reload to get the latest version.'
            : 'Nothing was lost. Try again; if it keeps happening, reload the app (the server may need a restart after an update).'}
        </p>
        <code className="eb-detail">{error.message}</code>
        <div className="eb-actions">
          {!chunk && (
            <button type="button" className="eb-btn" onClick={() => this.setState({ error: null })}>
              <FiRotateCcw size={13} /><span>Try again</span>
            </button>
          )}
          <button type="button" className="eb-btn primary" onClick={() => window.location.reload()}>
            <FiRefreshCw size={13} /><span>Reload</span>
          </button>
        </div>
      </div>
    );
  }
}
