"""Keeps the docs navigable: links, the AGENTS.md index, and comments that
cite a doc section by name must all point at something that exists."""
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
DOCS = sorted((ROOT / 'docs').glob('*.md'))
MARKDOWN = [ROOT / 'README.md', ROOT / 'AGENTS.md', *DOCS, *(ROOT / 'tests').rglob('*.md')]
SOURCES = [
    path
    for folder in ('drawbridge', 'scripts', 'tests', 'frontend/src')
    for path in (ROOT / folder).rglob('*')
    if path.suffix in {'.py', '.ts', '.vue'} and path != Path(__file__)
]

# docs/x.md, "Section" / [x.md](x.md) ("Section") / `docs/x.md`, "Section"
CITATION = re.compile(r'(\w+\.md)[`)]*,? \(?"([^"]+)"')


def _citations(text):
    # Join wrapped lines, dropping the comment marker each one starts with
    return CITATION.findall(re.sub(r'\s*\n\s*(?:#|//|\*)?\s*', ' ', text))


def _headings(path):
    prose = re.sub(r'^```.*?^```', '', path.read_text(), flags=re.M | re.S)
    return set(re.findall(r'^#+ (.+)$', prose, re.M))


def test_relative_links_resolve():
    broken = [
        f'{path.relative_to(ROOT)}: {target}'
        for path in MARKDOWN
        for target in re.findall(r'\]\(([^)#\s]+)', path.read_text())
        if '://' not in target and not (path.parent / target).exists()
    ]
    assert not broken


def test_agents_index_is_complete():
    text = (ROOT / 'AGENTS.md').read_text()
    assert not [doc.name for doc in DOCS if f'docs/{doc.name}' not in text]

    table = '\n'.join(line for line in text.splitlines() if line.startswith('|'))
    paths = re.findall(r'`([^`]+)`', table)
    assert paths
    assert not [path for path in paths if not (ROOT / path).exists()]


def test_cited_sections_exist():
    headings = {doc.name: _headings(doc) for doc in DOCS}
    cited = [
        (path.relative_to(ROOT), doc, section)
        for path in MARKDOWN + SOURCES
        for doc, section in _citations(path.read_text())
        if doc in headings
    ]
    assert cited
    assert not [c for c in cited if c[2] not in headings[c[1]]]


def test_citation_wrapped_across_comment_lines():
    assert _citations('# see docs/a.md, "One\n    # two".') == [('a.md', 'One two')]
    assert _citations('// (see docs/a.md "One\n  // two")') == [('a.md', 'One two')]
