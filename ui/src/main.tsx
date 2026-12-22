import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import './theme.css'
import App from './App.tsx'
import { ReadyGate } from './components/ReadyGate'
import { ErrorBoundary } from './components/ErrorBoundary'

// browsers treat clip on the root as hidden, so code could still scroll the window: put it back
addEventListener('scroll', () => { if (scrollX || scrollY) scrollTo(0, 0) }, { passive: true })

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ErrorBoundary>
      <ReadyGate>
        <App />
      </ReadyGate>
    </ErrorBoundary>
  </StrictMode>,
)
