import vue from 'eslint-plugin-vue'
import tseslint from 'typescript-eslint'

export default [
  { ignores: ['dist/**', 'node_modules/**'] },
  ...vue.configs['flat/base'],
  { files: ['**/*.ts'], languageOptions: { parser: tseslint.parser } },
  { files: ['**/*.vue'], languageOptions: { parserOptions: { parser: tseslint.parser } } },
  {
    files: ['**/*.{js,ts,vue}'],
    rules: {
      'no-debugger': 'error',
      'no-dupe-keys': 'error',
      'no-restricted-syntax': ['error', {
        selector: "AssignmentExpression[left.property.name='innerHTML'], AssignmentExpression[left.property.value='innerHTML']",
        message: 'Use textContent for text or a reviewed HTML sanitizer and rendering boundary.',
      }],
    }
  },
  {
    files: ['**/*.vue'],
    rules: { 'vue/no-duplicate-attributes': 'error', 'vue/no-parsing-error': 'error', 'vue/no-v-html': 'error' }
  }
]
