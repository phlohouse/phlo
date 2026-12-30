//  @ts-check

import { tanstackConfig } from '@tanstack/eslint-config'
import jsxA11y from 'eslint-plugin-jsx-a11y'

// Every page is made of the same parts. Something missing is added to the part, not drawn on a page.
const sharedParts = {
  table: 'DataTable from components/ui/table',
  select: 'Select from components/ui/select',
  input:
    'Input, SearchInput or FileInput from components/ui/input, or CheckLine from components/ui/checkbox',
  textarea: 'Textarea from components/ui/input',
  button: 'Button from components/ui/button',
  aside: 'SidePanel or SideList from components/ui/side',
  dl: 'Facts or FactGrid from components/ui/facts',
  details: 'Fold from components/ui/fold',
  h1: 'Heading from components/ui/heading',
  h2: 'Heading from components/ui/heading',
  h3: 'Heading from components/ui/heading',
  h4: 'Heading from components/ui/heading',
}

export default [
  {
    ignores: [
      '**/.output/**',
      '**/dist/**',
      '**/node_modules/**',
      '**/eslint.config.js',
      '**/prettier.config.js',
    ],
  },
  ...tanstackConfig,
  jsxA11y.flatConfigs.recommended,
  {
    files: ['*/observatory_ui/**/*.{ts,tsx}'],
    languageOptions: {
      parserOptions: {
        project: `${import.meta.dirname}/tsconfig.extensions.json`,
      },
    },
  },
  {
    rules: {
      '@typescript-eslint/no-unnecessary-condition': 'off',
      complexity: ['error', 15],
      'jsx-a11y/label-has-associated-control': [
        'error',
        { controlComponents: ['Input', 'Select', 'Textarea'] },
      ],
      'jsx-a11y/no-noninteractive-tabindex': [
        'error',
        { roles: ['region', 'table', 'tabpanel'] },
      ],
    },
  },
  {
    // Pages in other packages follow the same rule. scripts/extensions.mjs checks those.
    files: ['src/**/*.tsx', '*/observatory_ui/**/*.tsx'],
    ignores: ['src/components/ui/**', '**/*.test.tsx'],
    rules: {
      'no-restricted-syntax': [
        'error',
        ...Object.entries(sharedParts).map(([tag, part]) => ({
          selector: `JSXOpeningElement[name.name='${tag}']`,
          message: `Do not draw <${tag}> on a page. Use ${part}.`,
        })),
        {
          selector:
            "JSXOpeningElement[name.name=/^[a-z]/] > JSXAttribute[name.name='role'][value.value='alert']",
          message:
            'Do not draw an error on a page. Use Said or Notice from components/ui/notice.',
        },
      ],
    },
  },
]
