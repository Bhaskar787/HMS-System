import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'
import translatePages from './i18n/transform.mjs'

// https://vite.dev/config/
export default defineConfig({
  plugins: [translatePages(), react(), tailwindcss()],
})
