import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { loadContent } from './shared/i18n/content'
import { savedLocale } from './shared/i18n/I18nProvider'

function start() {
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
}

// Fetch the saved language first, so a Nepali page never appears in English for a moment.
void loadContent(savedLocale()).catch(() => undefined).then(start)
