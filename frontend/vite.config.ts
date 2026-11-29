import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// In development the API runs separately on port 8000.
export default defineConfig({
  plugins: [react()],
  // three.js (the 3D workshop) is its own chunk, loaded only on that page
  build: { chunkSizeWarningLimit: 600 },
  server: { port: 5173, proxy: { '/api': 'http://localhost:8000' } },
})
