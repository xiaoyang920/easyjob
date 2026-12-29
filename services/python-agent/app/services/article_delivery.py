"""Public presentation of article evidence, separate from the audited chunk IDs."""
import re

ARTICLE_ID = re.compile(r'[1-9][0-9]{0,18}')
# Keep examples out of both link rewriting and recommendation selection.
CODE = r'(?P<code>```[\s\S]*?(?:```|\Z)|~~~[\s\S]*?(?:~~~|\Z)|`[^`\n]*`)'
# A site article can appear as a Markdown destination, an autolink or bare prose.
ARTICLE = re.compile(
    CODE + r'|(?P<open>\[[^\[\]\n]*\]\(|<)?'
    r'(?P<url>(?P<host>(?:(?:https?:)?//|www\.)[a-z0-9.\-]+(?::[0-9]+)?|easyjob\.com)?'
    r'/article/(?P<id>[a-z0-9_-]+)/?(?![a-z0-9_/-])(?:[?#][^\s<>\[\]()，。；！？」』]*)?)'
    r'(?(open)[)>])', re.I | re.ASCII)
MARKERS = re.compile(CODE + r'|(?P<refs>(?:\[(?:[a-z][a-z0-9_]*:)?(?:web)?\d+\](?!\())+)')


def article_href(article_id):
    value = str(article_id or '')
    return '/article/' + value if ARTICLE_ID.fullmatch(value) else None


def article_links(text, sources):
    """Never take a site origin from generated prose. Preserve unrelated web URLs."""
    linked = set()
    if '/article/' not in text.lower():
        return text, linked
    known = {str(c['articleId']) for c in sources if article_href(c.get('articleId'))}
    external = {c['url'] for c in sources if not c.get('articleId') and c.get('url')}

    def replace(match):
        if match['code']:
            return match[0]
        aid, host = match['id'], (match['host'] or '').lower()
        if not host and not match['open'] and match.start() and re.match(r'[a-zA-Z0-9_/.=-]', text[match.start()-1]):
            return match[0]  # Not a root-relative path (e.g. /docs/article/42).
        if host and 'easyjob.' not in host:
            if match['url'] in external:
                return match[0]
            prefix = text[max(0, match.start() - 26):match.start()]
            if aid not in known and not re.search(r'(?:站内|本站|平台)(?:文章)?(?:链接|地址)?[：:\s*]*$', prefix):
                return match[0]
        if aid not in known:
            return '（未核实站内链接）'
        linked.add(aid)
        href = article_href(aid)
        label = match['open']
        if label and label.startswith('[') and '/article/' not in label.lower():
            return label + href + ')'
        return f'[查看文章]({href})'

    return ARTICLE.sub(replace, text), linked


def group_sources(text, citations):
    """Expose one badge per article, retaining the original section on each fragment."""
    groups, aliases, sources = {}, {}, []
    for source in citations:
        href = article_href(source.get('articleId'))
        if not href:
            sources.append(source)
            continue
        if href not in groups:
            groups[href] = {**source, 'href': href, 'fragments': []}
            sources.append(groups[href])
        group = groups[href]
        aliases[str(source['id'])] = str(group['id'])
        fragment = {key: source[key] for key in
                    ('id', 'chunkId', 'chunkIndex', 'sectionPath', 'excerpt') if key in source}
        group['fragments'].extend(source.get('fragments') or [fragment])

    def remap(match):
        if match['code']:
            return match[0]
        ids = match['refs'][1:-1].split('][')
        return ''.join(f'[{cid}]' for cid in dict.fromkeys(aliases.get(i, i) for i in ids))

    if len(sources) < len(citations):
        text = MARKERS.sub(remap, text)
        # Older clients only render the excerpt in the source tooltip.
        for group in groups.values():
            if len(group['fragments']) > 1:
                lines = []
                for fragment in group['fragments']:
                    path = fragment.get('sectionPath') or []
                    heading = path[-1] if path else f"片段 {len(lines) + 1}"
                    lines.append(f"{heading} · {(fragment.get('excerpt') or '')[:120]}")
                group['excerpt'] = '\n'.join(lines)[:1200]
    return text, sources


def present_answer(result, *, history=False):
    """Apply the same projection to live replies, resumed streams and old messages."""
    body, cards = ('content', 'articleCards') if history else ('reply', 'articles')
    if (not result.get(body) or result.get('interrupted') or result.get('draft_article_id')
            or result.get('draftArticleId') or (history and result.get('role') != 'assistant')):
        return result
    citations = result.get('citations') or []
    articles = result.get(cards) or []
    text, linked = article_links(result[body], [*citations, *articles])
    projected = dict(result)
    if citations:
        text, projected['citations'] = group_sources(text, citations)
    projected[body] = text
    if articles:
        # A citation can explain why a search candidate was rejected. Only an
        # explicit link to an evidenced article opts it into the card list.
        projected[cards] = [card for card in articles if str(card['articleId']) in linked]
    return projected
