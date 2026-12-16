import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      // Python removebg microservice (server/main.py). The web app is 100%
      // TypeScript; Python only does background removal / PSD conversion.
      '/api': 'http://127.0.0.1:8001',
    },
  },
})
