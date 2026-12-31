/** Starts the demo. */
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router'
import { AppProvider, showKept } from '@phlohouse/ui'
import { App } from './app'
import './styles.css'

showKept()
createRoot(document.getElementById('root')!).render(
  <AppProvider>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </AppProvider>,
)
