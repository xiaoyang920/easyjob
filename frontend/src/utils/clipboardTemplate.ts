/** Parse clipboard markup in an inert document. Sanitize before handing it to the editor. */
export function clipboardTemplate(html: string, dom: Document = document): HTMLTemplateElement {
  const template = dom.createElement('template')
  // eslint-disable-next-line no-restricted-syntax -- The raw nodes stay in inert template content.
  template.innerHTML = html
  return template
}
