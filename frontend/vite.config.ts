import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Geliştirme sırasında /api ile başlayan istekler backend'e yönlendirilir.
// Docker içinde backend adresi BACKEND_URL ortam değişkeninden gelir.
const backendUrl = process.env.BACKEND_URL ?? 'http://localhost:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      '/api': {
        target: backendUrl,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
