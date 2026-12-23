import { Extension } from '@tiptap/core'
import { articleTextStyle } from '../../utils/articleTextStyle.ts'

// Reuse the article style allowlist on import and serialization. These values
// belong to the block so selection changes never modify inline marks.
const styles = [
  ['alignment', 'text-align'],
  ['indent', 'margin-left'],
  ['ink', 'color'],
  ['highlight', 'background-color'],
  ['firstLine', 'text-indent'],
  ['lineHeight', 'line-height'],
  ['size', 'font-size'],
] as const
export const paragraphStyle = Extension.create({
  name: 'paragraphStyle',
  addGlobalAttributes() {
    return [
      {
        types: ['paragraph', 'heading'],
        attributes: Object.fromEntries(
          styles.map(([key, property]) => [
            key,
            {
              default: null,
              parseHTML: (element: HTMLElement) => element.style.getPropertyValue(property) || null,
              renderHTML: (attrs: Record<string, unknown>) => {
                const value = attrs[key]
                if (typeof value !== 'string' || /[;{}]/.test(value)) return {}
                const style = articleTextStyle('p', property + ': ' + value)
                return style ? { style } : {}
              },
            },
          ]),
        ),
      },
    ]
  },
})
