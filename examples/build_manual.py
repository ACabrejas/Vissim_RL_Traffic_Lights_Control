"""Print the public MkDocs navigation as a linked, offline A4 manual."""
from __future__ import annotations

import argparse
from itertools import groupby
import json
from pathlib import Path
import re
from importlib.metadata import version
from urllib.parse import quote, unquote, urlsplit

from markdown_it import MarkdownIt
from markdown_it.tree import SyntaxTreeNode
import pymupdf
import typst
import yaml

from junctionrl.reward_catalog import REWARD_CATALOG

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
REPO = "https://github.com/ACabrejas/JunctionRL/blob/main/"
OUTPUT = ROOT / "dist" / "JunctionRL-manual.pdf"
MD = MarkdownIt().enable("table")

STYLE = r'''
#let ink = rgb("#143449")
#let accent = rgb("#006a68")
#let pale = rgb("#eff6f6")
#let rule = rgb("#c9dce1")
#let mono = "DejaVu Sans Mono"
#set document(title: "JunctionRL · Software manual")
#set text(font: ("Libertinus Serif", "DejaVu Sans Mono"), lang:"en", region:"GB",
          fill:rgb("#172f3b"), size:11pt)
#set par(leading: .58em, spacing: .82em)
#show link: set text(fill:accent)
#show heading: h => block(sticky:true, above:14pt, below:7pt)[
  #text(fill:ink, weight:"bold", size:if h.level==1 {23pt} else if h.level==2 {15pt} else {12pt}, h.body)]
#let code(s) = text(font:mono, size:.84em, fill:rgb("#16495b"), s)
#let example(s) = block(fill:pale, stroke:(left:2pt+accent), width:100%, inset:9pt, breakable:false)[
  #set par(leading:.43em)
  #text(font:mono,size:8.6pt,s)]
#let plate(w, ..cells) = block(width:100%)[
  #set text(size:9.5pt)
  #set par(leading:.5em)
  #set table(stroke:none,inset:(x:5pt,y:4pt),fill:(_,y)=>if y==0 {ink} else if calc.even(y) {pale})
  #show table.cell.where(y:0): set text(fill:white,weight:"bold")
  #table(columns:w,..cells)]
#let running(group,chapter) = [
  #text(size:9pt,fill:accent,weight:"bold",upper(group))
  #h(1fr)#text(size:9pt,fill:ink,chapter)
  #line(length:100%,stroke:.7pt+rule)]
#let foot = context [
  #line(length:100%,stroke:.7pt+rule)
  #text(size:9pt,fill:ink)[JunctionRL    /    #link(<contents>)[Contents]]
  #h(1fr)#text(size:9pt,fill:ink)[#counter(page).display("1 / 1",both:true)]]
#let entry(id,title,gap:2.4pt) = block(width:100%,above:gap,below:gap)[
  #link(id)[#title #box(width:1fr,repeat(gap:4pt)[#text(fill:rule)[·]])
  #context counter(page).at(id).first()]]
#set page(paper:"a4",margin:(x:21mm,top:23mm,bottom:23mm),fill:ink)
#text(fill:rgb("#69dfc7"),font:mono,size:11pt)[SOFTWARE MANUAL]
#v(11mm)
#text(fill:white,size:33pt,weight:"bold")[JunctionRL]
#v(6pt)
#text(fill:white,size:19pt)[Traffic signal control and reinforcement learning]
#v(20mm)
#block(fill:white,inset:7pt,radius:4pt)[#image("docs/results/junctions.svg",width:100%)]
#v(1fr)
#line(length:100%,stroke:.8pt+rgb("#69dfc7"))
#text(fill:white,size:12pt)[Simulation   /   Control   /   Learning   /   Evaluation]
#h(1fr)#text(fill:white,size:11pt)[junctionrl   VERSION]
#set page(fill:white,header:running("Software manual","Navigation"),footer:foot)
#heading(level:1)[Contents]<contents>
#text(fill:accent)[Choose a chapter or use the document outline. Each footer links back here.]
'''


def string(s):
    return json.dumps(s, ensure_ascii=False)


def slug(s):
    return re.sub(r"[-\s]+", "-", re.sub(r"[^\w\s-]", "", s.lower())).strip("-")


def chapters(nav, group="Introduction"):
    for item in nav:
        for title, value in item.items():
            if isinstance(value, list):
                yield from chapters(value, title)
            else:
                yield group, title, DOCS / "index.md" if value == "index.md" else ROOT / value


def heading(node):
    return node.children[0].content


def table(node, render):
    rows = [row.children for part in node.children for row in part.children]
    lengths = [max(len(cell.children[0].content) if cell.children else 0 for cell in col)
               for col in zip(*rows, strict=True)]
    weights = [max(3, min(12, n**.5)) for n in lengths]
    # Reserve the width of long identifiers before distributing the rest by column length.
    widths = [13 + 4.9 * max((len(word) for cell in col for node in cell.walk()
                              if node.type in ("text", "code_inline") for word in node.content.split()),
                             default=1) for col in zip(*rows, strict=True)]
    if sum(widths) < 475:
        remaining = 475 - sum(widths)
        weights = [v + remaining * w / sum(weights) for v, w in zip(widths, weights, strict=True)]
    columns = "(" + "".join(f"{w:.2f}fr," for w in weights) + ")"
    items = []
    for i, row in enumerate(rows):
        cells = ",".join("[" + render(cell) + "]" for cell in row)
        items.append(f"table.header({cells})" if not i else cells)
    return f"#plate({columns}," + ",\n".join(items) + ")\n\n"


def chapter_nodes(source):
    tree = SyntaxTreeNode(MD.parse(source.read_text(encoding="utf8")))
    if not tree.children or tree.children[0].tag != "h1":
        raise ValueError(f"{source} must start with a title")
    return tree.children


def render_chapter(index, group, title, source, files):
    nodes = chapter_nodes(source)
    anchor = source.stem
    header = f'#set page(header:running({string(group)}, {string(title)}))\n'
    header += f'#text(fill:accent,font:mono,size:10pt)[CHAPTER {index:02}]\n'
    header += f'#heading(level:1, {string(heading(nodes[0]))})<{anchor}>\n\n'

    def target(href):
        url = urlsplit(href)
        if url.scheme:
            return string(href)
        local = (source.parent / unquote(url.path)).resolve() if url.path else source
        if local in files:
            return "<" + local.stem + ("-" + url.fragment if url.fragment else "") + ">"
        path = quote(local.relative_to(ROOT).as_posix())
        return string(REPO + path + ("#" + url.fragment if url.fragment else ""))

    def render(n):
        kind = n.type
        if kind == "text":
            return "#text(" + string(n.content) + ")"
        if kind == "code_inline":
            return "#code(" + string(n.content) + ")"
        if kind in ("fence", "code_block"):
            body = n.content.rstrip("\n")
            return f"#example({string(body)})\n\n"
        if kind == "softbreak":
            return " "
        if kind == "hardbreak":
            return "#linebreak()"
        if kind == "heading":
            label = f"{anchor}-{slug(heading(n))}"
            return f"#heading(level:{n.tag[1]}, {string(heading(n))})<{label}>\n\n"
        if kind == "table":
            return table(n, render)
        if kind == "image":
            path = (source.parent / n.attrs["src"]).resolve().relative_to(ROOT).as_posix()
            return f"#image({string(path)},width:100%,alt:{string(n.content)})"
        if kind in ("bullet_list", "ordered_list"):
            items = ",".join("[" + render(x).strip() + "]" for x in n.children)
            return f"#{'list' if kind=='bullet_list' else 'enum'}({items})\n\n"
        body = "".join(render(x) for x in n.children)
        if kind in ("inline", "th", "td", "list_item"):
            return body
        if kind == "paragraph":
            return body+"\n\n"
        if kind == "link":
            return f"#link({target(n.attrs['href'])})[{body}]"
        if kind in ("strong", "em"):
            return f"#{'strong' if kind=='strong' else 'emph'}[{body}]"
        if kind == "hr":
            return "#line(length:100%,stroke:1pt+rule)\n\n"
        if kind == "blockquote":
            return "#block(fill:pale,inset:8pt)["+body+"]\n\n"
        raise ValueError(f"Unsupported Markdown element {kind} in {source}")

    if anchor != "reward-reference":
        return header + "".join(map(render, nodes[1:]))

    # Keep an equation, its input contract and its example together on one page.
    sections = {}
    introduction = []
    current = introduction
    for n in nodes[1:]:
        if n.type == "heading" and heading(n) in REWARD_CATALOG:
            current = sections[heading(n)] = []
        current.append(n)
    if set(sections) != set(REWARD_CATALOG):
        raise ValueError("The reward reference does not cover the current catalogue")
    body = [header, *map(render, introduction)]
    body.append('#pagebreak()\n#heading(level:2)[Reward index]\n')
    body.append('#text(size:10pt)[#columns(2,gutter:18pt)[')
    for i, name in enumerate(sorted(sections)):
        if i == (len(sections)+1)//2:
            body.append('#colbreak()\n')
        body.append(f'#entry(<{anchor}-{name}>,{string(name)},gap:8pt)\n')
    body.append("]]\n#pagebreak()\n")
    for section in sections.values():
        body.append("#block(width:100%,breakable:false,below:13pt)[\n#set text(size:10pt)\n"
                    + "".join(map(render, section)) + "]\n")
    return "".join(body)


def document(entries, compact=()):
    parts = [STYLE.replace("VERSION", version("junctionrl"))]
    files = {source for _, _, source in entries}
    for group, group_rows in groupby(enumerate(entries, 1), key=lambda r: r[1][0]):
        parts.append(f'#block(sticky:true,above:9pt)[#text(fill:ink,size:13pt,weight:"bold",{string(group)})]\n')
        for i, (_, title, source) in group_rows:
            parts.append(f'#entry(<{source.stem}>,{string(f"{i:02}   {title}")})\n')
    for i, row in enumerate(entries, 1):
        if i in compact:
            parts.append("#set par(leading:.46em,spacing:.65em)\n#set text(size:10.3pt)\n")
        parts.append(render_chapter(i, *row, files))
        if i in compact:
            parts.append("#set text(size:11pt)\n#set par(leading:.58em,spacing:.82em)\n")
    return "".join(parts)


def short_tails(pdf):
    """Choose a slightly tighter layout for chapters spilling a few lines onto a final page."""
    with pymupdf.open(stream=pdf, filetype="pdf") as book:
        starts = [p for level, _, p in book.get_toc() if level == 1][1:] + [len(book)+1]
        return {i for i, (start, end) in enumerate(zip(starts, starts[1:]), 1)
                if end > start+1 and not book[end-2].get_text(clip=(0, 195, 595, 780)).strip()}


def proof(pdf, entries):
    with pymupdf.open(stream=pdf, filetype="pdf") as book:
        toc = book.get_toc()
        if sum(level == 1 for level, _, _ in toc) != len(entries)+1:
            raise ValueError("Expected one bookmark per chapter and one for the contents")
        if toc[1][2] != toc[0][2] + 1:
            raise ValueError("Contents spill onto a second page. Review chapter spacing.")
        if missing := set(REWARD_CATALOG).difference(title for _, title, _ in toc):
            raise ValueError(f"Missing reward bookmarks: {missing}")
        destinations = {link.get("nameddest") for p in book for link in p.get_links()}
        if any(src.stem not in destinations for _, _, src in entries):
            raise ValueError("Incomplete chapter links in contents")
        for page in book:
            if not page.get_text(clip=(0, 55, 595, 785)).strip():
                raise ValueError(f"Empty page {page.number+1}")
            for word in page.get_text("words"):
                if word[0] < 50 or word[2] > page.rect.width-50 or word[3] > page.rect.height:
                    raise ValueError(f"Text outside page {page.number+1}")
        return len(book)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    nav = yaml.safe_load((ROOT / "mkdocs.yml").read_text(encoding="utf8"))["nav"]
    entries = list(chapters(nav))
    try:
        pdf = typst.compile(document(entries).encode(), root=str(ROOT))
        if compact := short_tails(pdf):
            pdf = typst.compile(document(entries, compact).encode(), root=str(ROOT))
    except typst.TypstError as error:
        raise SystemExit(error.diagnostic) from error
    pages = proof(pdf, entries)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(pdf)
    print(f"{args.output} · {len(entries)} chapters · {len(REWARD_CATALOG)} rewards · {pages} pages")


if __name__ == "__main__":
    main()
