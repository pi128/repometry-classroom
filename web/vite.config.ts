/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { port: 5173 },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    globals: true,
    css: false,
    // Matches the 5s findBy* ceiling in src/test/setup.ts: a test that renders
    // the whole App, clicks, and waits twice can pass 5s on a busy machine.
    testTimeout: 15_000,
  },
})
