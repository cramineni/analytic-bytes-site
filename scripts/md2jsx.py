#!/usr/bin/env python3
"""Markdown -> JSX body converter for app/library/essays.tsx.

Lives in the repo rather than /tmp because it was rebuilt from scratch three
times after the sandbox recycled, and each rebuild reintroduced a bug that had
already been fixed once.

Every rule below exists because its absence broke a real fold:

  body split      take everything after the FIRST frontmatter separator. Taking
                  the last one discarded the whole body of any file with a '---'
                  rule near the end (validity_layer: 47k chars -> 10k).
  rules           a '---' with no blank line above glues to the paragraph before
                  it, so it never registers as its own block.
  dek             the italic line after the H1 is the subtitle; it has its own
                  JSX field and must not be emitted as a body paragraph.
  link titles     sibling AB pieces and artifacts are linked in PLAIN text
                  (measured: 138 plain vs 12 italic; 25 vs 0 for ArtifactLink).
                  External publication titles keep their italics in the anchor.
  NumList         numbered lists sit inside <NumList> wrappers in the markdown
                  too, so the wrapper is stripped before the items are split.
  entities        body prose uses HTML entities; alt/caption are string fields
                  and take raw Unicode.
  quotes          the markdown uses straight ASCII quotes; curl them first.
"""
import html, re

ACLS = ('text-accent hover:text-accent-2 no-underline border-b border-line-2 '
        'hover:border-accent pb-px')


def smart(s):
    out, open_d = [], True
    for ch in s:
        if ch == '"':
            out.append('“' if open_d else '”'); open_d = not open_d
        elif ch == "'":
            out.append('’')
        else:
            out.append(ch)
    return ''.join(out)


def entities(s):
    s = smart(s).replace('&', '&amp;')
    for a, b in (('—', '&mdash;'), ('–', '&ndash;'), ('’', '&rsquo;'),
                 ('‘', '&lsquo;'), ('“', '&ldquo;'), ('”', '&rdquo;'),
                 ('…', '&hellip;')):
        s = s.replace(a, b)
    return s


def _emph(x):
    x = re.sub(r'(?<!\*)\*\*([^*]+)\*\*(?!\*)', r'<B>\1</B>', x)
    return re.sub(r'(?<!\*)\*([^*]+)\*(?!\*)', r'<I>\1</I>', x)


def inline(md):
    # Backticks map to the registry's <C> code primitive (21 existing uses).
    # Left literal they reach the page as backtick characters, and the drift
    # check reports the paragraph as edited forever, because md_units strips
    # backticks while the JSX side kept them.
    md = re.sub(r'`([^`]+)`', r'<C>\1</C>', md)
    slots = []

    # SOME MARKDOWN CARRIES RAW JSX, NOT MARKDOWN LINKS.
    # cronbach_wrote_both_halves writes its cross-references as literal
    # <InternalLink slug="x">text</InternalLink> rather than [text](/library/x).
    # Everything downstream here curls quotes and escapes entities, which turned
    # slug="x" into slug=&ldquo;x&rdquo; and produced JSX that does not parse.
    # Park the opening tags before any of that runs and restore them after, so
    # attributes survive verbatim while the text between tags is still processed.
    tags = []

    def _park(m):
        tags.append(m.group(0))
        return '\x02TAG%d\x02' % (len(tags) - 1)

    md = re.sub(r'<(?:InternalLink|ArtifactLink|C|I|B)\b[^>]*>|</(?:InternalLink|ArtifactLink|C|I|B)>',
                _park, md)

    def link(m):
        text, url = m.group(1), m.group(2)
        if url.startswith('/library/') and text.startswith('*') and text.endswith('*'):
            text = text.strip('*')                      # house: siblings link plain
        inner = _emph(entities(text))
        if url.startswith('/library/artifacts/'):
            tag = '<ArtifactLink slug="%s">%s</ArtifactLink>' % (url.rsplit('/', 1)[1], inner)
        elif url.startswith('/library/') and not url.endswith('.svg'):
            tag = '<InternalLink slug="%s">%s</InternalLink>' % (url.rsplit('/', 1)[1], inner)
        else:
            tag = '<a href="%s" target="_blank" rel="noopener" className="%s">%s</a>' % (url, ACLS, inner)
        slots.append(tag)
        return '\x00%d\x00' % (len(slots) - 1)

    s = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', link, md)
    s = _emph(entities(s))
    for n, r in enumerate(slots):
        s = s.replace('\x00%d\x00' % n, r)
    out = s
    for i, t in enumerate(tags):
        out = out.replace('\x02TAG%d\x02' % i, t)
    return out


def convert(md_path, brief_jsx, tail_jsx):
    md = open(md_path).read()
    body = md.split('\n---\n', 1)[1] if '\n---\n' in md else md
    body = re.sub(r'(?m)^[ \t]*(-{3,}|\*{3,}|_{3,})[ \t]*$', '\n\n---\n\n', body)
    body = re.sub(r'<!--.*?-->', '', body, flags=re.S)
    body = re.split(r'<SeeAlso>|## Read next', body)[0]

    out, inbrief, seen_h1 = [brief_jsx], False, False
    paras = re.split(r'\n\s*\n', body)
    k = 0
    while k < len(paras):
        # <Table> wrappers sit around pipe tables in the markdown the same way
        # <NumList> sits around numbered lists. Left in place the block does not
        # start with "|", so the table handler never sees it and the whole thing
        # reaches the page as a paragraph containing a literal <Table> tag --
        # which tsc catches as an undefined component, but only because the name
        # happens to look like one.
        p = re.sub(r'</?(NumList|NumItem|Brief|Table)>', '', paras[k]).strip(); k += 1
        if not p:
            continue
        if set(p) <= set('-*_ ') and len(p) >= 3:
            inbrief = False; continue
        if p.startswith('# '):
            seen_h1 = True; continue
        if p.lstrip('#').strip('*').strip().lower().startswith('in brief'):
            inbrief = True; continue
        if p.startswith('## '):
            inbrief = False; seen_h1 = False
            out.append('\n        <H2>%s</H2>' % inline(p[3:].strip())); continue
        if seen_h1 and p.startswith('*') and p.endswith('*') and '](' not in p and len(p) < 300:
            seen_h1 = False; continue                   # the dek
        seen_h1 = False
        if inbrief:
            continue
        m = re.match(r'!\[([^\]]*)\]\(([^)]+)\)\s*$', p)
        if m:
            alt, src, cap = m.group(1), m.group(2), ''
            if k < len(paras):
                nxt = paras[k].strip()
                # A caption may contain a markdown link. Figure takes caption as
                # a plain string, so the link cannot render -- but the previous
                # guard rejected the whole line when it saw one, which dropped
                # the caption silently and pushed it into the body as a
                # paragraph. Keep the sentence, flatten the link to its text,
                # the same treatment table cells get.
                if nxt.startswith('*') and nxt.endswith('*'):
                    raw = nxt.strip('*').strip()
                    k += 1
                    # A caption that links to another LIBRARY page (an essay or
                    # an artifact) keeps the link: Figure accepts JSX for the
                    # caption, and the artifact's "referenced in" reverse index
                    # depends on that ArtifactLink existing. External links are
                    # still flattened to text, as before.
                    if re.search(r'\]\(/library/', raw):
                        raw = re.sub(r'\[([^\]]+)\]\((?!/library/)[^)]+\)', r'\1', raw)
                        out.append('\n        <Figure\n          src="%s"\n          alt="%s"\n          caption={<>%s</>}\n        />'
                                   % (src, smart(alt), inline(raw)))
                        continue
                    cap = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', raw)
            out.append('\n        <Figure\n          src="%s"\n          alt="%s"\n          caption="%s"\n        />'
                       % (src, smart(alt), smart(cap)))
            continue
        # TABLES. A markdown pipe table has no <P> equivalent: emitted as a
        # paragraph it reaches the page as raw "| layer | items |" text. The
        # registry already carries EssayTable (headers, rows) for exactly this.
        if p.lstrip().startswith('|') and p.count('\n') >= 2:
            lines = [l.strip() for l in p.strip().split('\n') if l.strip()]
            cells = lambda l: [c.strip() for c in l.strip('|').split('|')]
            headers = cells(lines[0])
            # Line 1 is the separator and carries alignment: "---:" means the
            # column is right-aligned. Dropping it left numeric columns
            # left-aligned inside full-width cells.
            align = ['right' if c.strip().endswith(':') else 'left'
                     for c in cells(lines[1])]
            rows = [cells(l) for l in lines[2:]]
            # CELLS ARE PLAIN STRINGS, NOT JSX.
            # EssayTable renders headers/rows as React text, so anything inline()
            # produces arrives on the page literally: "**Total**" came through as
            # "<B>Total</B>" and "Voice & Editorial" as "Voice &amp; Editorial".
            # Cells take the same treatment as alt and caption -- curled quotes,
            # raw Unicode, markdown emphasis stripped rather than converted.
            def cell(x):
                x = re.sub(r'\*\*(.+?)\*\*', r'\1', x)      # bold
                x = re.sub(r'(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)', r'\1', x)   # italic
                x = re.sub(r'`([^`]+)`', r'\1', x)          # code
                return smart(x).replace('"', '\\"')
            fmt = lambda xs: '[' + ', '.join('"%s"' % cell(x) for x in xs) + ']'
            extra = ('\n          align={%s}' % fmt(align)) if 'right' in align else ''
            out.append('\n        <EssayTable\n          headers={%s}%s\n          rows={[\n%s\n          ]}\n        />'
                       % (fmt(headers), extra,
                          '\n'.join('            %s,' % fmt(r) for r in rows)))
            continue

        # BULLET LISTS. The library has no bullet primitive and does not want
        # one: labelled enumerations are written as one paragraph per item with
        # the label bolded, which is the same pattern as the Reconfigure /
        # Re-teach / Re-map triad. Emitting the block as a single <P> ran all
        # the items together into one run-on paragraph.
        if len(re.findall(r'(?m)^\s*[-*+] ', p)) >= 2:
            for item in re.split(r'(?m)^\s*[-*+] ', p):
                item = item.strip()
                if item:
                    out.append('\n        <P>\n          %s\n        </P>' % inline(item))
            continue

        if len(re.findall(r'(?m)^\s*\d+\.\s', p)) >= 2:
            items = [x for x in re.split(r'(?m)^\s*\d+\.\s+', p) if x.strip()]
            inner = '\n'.join('          <NumItem n={%d}>\n            %s\n          </NumItem>'
                              % (n + 1, inline(it.strip())) for n, it in enumerate(items))
            out.append('\n        <NumList>\n%s\n        </NumList>' % inner); continue
        out.append('\n        <P>\n          %s\n        </P>' % inline(p))
    out.append(tail_jsx)
    return ''.join(out)


def tail_from_md(md_path, registry_titles):
    """Build the <SeeAlso> + <MetaNote> JSX from the MARKDOWN, not from the
    JSX already on the page.

    WHY: a fold that regenerated only the body and reused the existing JSX tail
    shipped a REVISED MetaNote's predecessor to the live site. The markdown is
    canonical for prose, and the MetaNote and the SeeAlso glosses are prose, so
    reusing the old tail silently discards whatever she rewrote there. Nothing
    catches it: the drift checker stops at <SeeAlso>, and preflight checks the
    MetaNote's shape rather than its text.

    SeeAlso TITLES COME FROM THE REGISTRY, never from the markdown link text.
    Fifteen SeeAlso titles once lost their terminal periods because a build
    script took the visible text and stripped punctuation. `registry_titles`
    is {slug: title}; a slug missing from it raises rather than guesses.
    """
    md = open(md_path).read()
    out = []
    sa = re.search(r'<SeeAlso>(.*?)</SeeAlso>', md, re.S)
    if sa:
        items = []
        for ln in sa.group(1).strip().split('\n'):
            ln = ln.strip()
            if not ln:
                continue
            # TWO MARKDOWN FORMS, both live in the corpus. Newer pieces write
            # the JSX tag; older ones write a markdown bullet with the title in
            # italics and the slug in the href. Handling only the first raised
            # on every pre-2026-11 piece.
            ln = re.sub(r'^[-*+]\s+', '', ln)
            m = (re.match(r'<(?:Internal|Artifact)Link slug="([^"]+)">.*?</(?:Internal|Artifact)Link>'
                          r'\s*[\u2014\u2013-]\s*(.+)$', ln, re.S)
                 or re.match(r'\[[^\]]+\]\(/library/(?:artifacts/)?([a-z0-9-]+)\)'
                             r'\s*[\u2014\u2013-]\s*(.+)$', ln, re.S))
            if not m:
                raise ValueError('unparsed SeeAlso line: %r' % ln[:80])
            slug, gloss = m.group(1), m.group(2).strip()
            # Glosses are written in the markdown as a continuation after the
            # dash, so they arrive lowercase. Every gloss on the page is a
            # capitalised sentence; match that.
            gloss = gloss[:1].upper() + gloss[1:]
            if slug not in registry_titles:
                raise KeyError('SeeAlso slug not in registry: %s' % slug)
            items.append('          <SeeAlsoItem\n            slug="%s"\n'
                         '            title="%s"\n            gloss="%s"\n          />'
                         % (slug, registry_titles[slug].replace('"', '\\"'),
                            smart(gloss).replace('"', '\\"')))
        out.append('        <SeeAlso>\n%s\n        </SeeAlso>' % '\n'.join(items))
    mn = re.search(r'<MetaNote>(.*?)</MetaNote>', md, re.S)
    if mn:
        paras = [p.strip() for p in re.split(r'\n\s*\n', mn.group(1).strip()) if p.strip()]
        out.append('        <MetaNote>\n%s\n        </MetaNote>'
                   % '\n'.join('          %s' % inline(p) for p in paras))
    return '\n'.join(out)
