/** Builds the demo the way an app that uses the package would. */
import { defineConfig } from 'vite'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'

export default defineConfig({ base: './', plugins: [tailwindcss(), react()] })
