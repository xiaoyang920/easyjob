import vue from 'eslint-plugin-vue'
import tseslint from 'typescript-eslint'

export default [
  { ignores: ['dist/**', 'node_modules/**'] },
  ...vue.configs['flat/base'],
  { files: ['**/*.ts'], languageOptions: { parser: tseslint.parser } },
  { files: ['**/*.vue'], languageOptions: { parserOptions: { parser: tseslint.parser } } },
  {
    files: ['**/*.{js,ts,vue}'],
    rules: { 'no-debugger': 'error', 'no-dupe-keys': 'error' }
  },
  {
    files: ['**/*.vue'],
    rules: { 'vue/no-duplicate-attributes': 'error', 'vue/no-parsing-error': 'error' }
  }
]
