"""Run-local progress for browser reads. Never write page samples to task results."""
import re
from collections import deque

_CLOCK = re.compile(r'(?<!\d)(?:[01]?\d|2[0-3]):[0-5]\d:[0-5]\d(?!\d)')
_REVISIT_LIMIT = 4


def _visible_text(text):
    text = ' '.join((text or '').split())
    # Ignore a ticking clock, but preserve lists of times and ordinary HH:MM values.
    if len(_CLOCK.findall(text)) == 1 and not _CLOCK.fullmatch(text):
        return _CLOCK.sub('<time>', text)
    return text


def _screen(page):
    controls = tuple((key, row.get('type'), row.get('label'), row.get('path'), row.get('selected'), row.get('expanded'),
                      row.get('checked'), row.get('url'))
                     for key in ('links', 'externalLinks', 'buttons', 'fields')
                     for row in page.get(key, []) if isinstance(row, dict))
    # Keep only a process-local fingerprint, not 24 full snapshots of authorized pages.
    return hash((page.get('origin'), page.get('path'), page.get('title'), _visible_text(page.get('text')), controls))


class BrowserProgress:
    """Bound repeated browsing without limiting the number of distinct pages a reader can visit."""

    def __init__(self):
        self.screens = deque(maxlen=24)
        self.samples = deque(maxlen=5)
        self.revisits = 0

    @property
    def stalled(self):
        return self.revisits >= _REVISIT_LIMIT

    def record(self, page, kind, outcome):
        # Form edits and submissions may change state invisible to the reader.
        # Never carry stale evidence past them or interfere with the submission guards.
        if kind in ('fill', 'keypress', 'press', 'visual_click') and outcome != 'page_refreshed':
            self.screens.clear()
            self.samples.clear()
            self.revisits = 0
        screen = _screen(page)
        if screen in self.screens:
            # Waiting on a streaming response and reading controls have their own limits.
            if kind in ('scroll', 'open', 'switch', 'click'):
                self.revisits += 1
            return
        self.revisits = 0
        self.screens.append(screen)
        if page.get('text') and not page.get('authChallenge'):
            self.samples.append({'origin': page.get('origin'), 'path': page.get('path'),
                                 'title': page.get('title'), 'text': page['text'][:900]})

    def excerpts(self, page, earlier):
        """Keep distinct prior evidence on this origin after the raw result window rolls over."""
        seen = {_visible_text(text[:900]) for text in [page.get('text') or '', *earlier]}
        result = []
        for sample in reversed(self.samples):
            key = _visible_text(sample['text'])
            if sample['origin'] == page.get('origin') and key not in seen:
                result.append(sample)
                seen.add(key)
                if len(result) == 3:
                    break
        return result[::-1]
