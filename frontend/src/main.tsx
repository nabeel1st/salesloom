import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter, RouterProvider } from 'react-router-dom'
import App from './App'
import { DialogHost } from './shared/ui/Dialog'
import { ErrorBoundary } from './shared/ui/ErrorBoundary'
import { ToastHost } from './shared/ui/Toast'

// One catch-all route: the app's own <Routes> do the matching. A data router is used so pages can warn before
// unsaved work is left (useBlocker). The last safety net: an error outside any page shows a message, never a blank window.
const router = createBrowserRouter([
  {
    path: '*',
    element: (
      <ErrorBoundary label="The app" fullScreen>
        <App />
      </ErrorBoundary>
    ),
  },
])

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <RouterProvider router={router} />
    <DialogHost />
    <ToastHost />
  </StrictMode>,
)
