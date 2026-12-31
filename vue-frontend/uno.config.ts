import { defineConfig, presetUno, presetAttributify } from 'unocss'
import transformerDirectives from '@unocss/transformer-directives'

export default defineConfig({
  presets: [
    presetUno(),
    presetAttributify(),
  ],
  transformers: [
    transformerDirectives(),
  ],
  shortcuts: {
    'card-base': 'bg-white rounded-lg shadow-sm border border-gray-100 p-6',
    'page-container': 'p-6 h-full overflow-auto',
    'flex-center': 'flex items-center justify-center',
    'text-ellipsis': 'overflow-hidden text-ellipsis whitespace-nowrap',
  },
  rules: [
    ['scrollbar-thin', {
      'scrollbar-width': 'thin',
      'scrollbar-color': '#d4d4d4 transparent',
    }],
  ],
})
