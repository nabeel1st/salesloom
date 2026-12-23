import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { DialogHost } from './shared/ui/Dialog'
import { ErrorBoundary } from './shared/ui/ErrorBoundary'
import { ToastHost } from './shared/ui/Toast'

// The last safety net: an error outside any page (pages have their own boundary) shows a message, never a blank window.
createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ErrorBoundary label="The app" fullScreen>
      <App />
    </ErrorBoundary>
    <DialogHost />
    <ToastHost />
  </StrictMode>,
)
