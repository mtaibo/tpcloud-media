import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// TPCloud's shared look (web/ui) comes from a checkout of tpcloud: ../../tpcloud by default, or
// wherever TPCLOUD_UI points. The page is served at /media/ and built into ../web.
const ui = process.env.TPCLOUD_UI || fileURLToPath(new URL('../../tpcloud/web/ui', import.meta.url))

export default defineConfig({
  base: '/media/',
  plugins: [vue()],
  resolve: { alias: { '@ui': ui }, dedupe: ['vue'] },
  server: { fs: { allow: ['..', ui] } },
  build: { outDir: '../web', emptyOutDir: true },
})
