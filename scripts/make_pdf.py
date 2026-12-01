"""Trasforma un file Markdown in un PDF impaginato, pronto da condividere.

    .venv/bin/python scripts/make_pdf.py docs/guida-applicazione.md
    .venv/bin/python scripts/make_pdf.py docs/guida-applicazione.md -o /tmp/guida.pdf

Perché non `pandoc`: qui non c'è LaTeX e non vogliamo aggiungere dipendenze al
progetto. Chromium sa già impaginare (è un motore di stampa), e pilotandolo via
DevTools (`Page.printToPDF`) si ottengono tre cose che la riga di comando
`--print-to-pdf` non dà: i numeri di pagina nel piè di pagina, i segnalibri
generati dalle intestazioni, e i margini esatti.

Dipendenze: `chromium` (o `google-chrome`) nel PATH, `websockets` (arriva con
`uvicorn[standard]`, quindi è già nel venv). Senza `websockets` si ripiega su
`--print-to-pdf`: PDF valido, ma senza numeri di pagina né segnalibri.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.request
from pathlib import Path

CHROMIUM_CANDIDATES = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable")

# A4 in pollici: printToPDF lavora in pollici
A4 = (8.27, 11.69)
MARGIN = {"top": 0.62, "bottom": 0.72, "left": 0.72, "right": 0.72}

CJK = re.compile(r"^[a-z0-9]+$")


# --------------------------------------------------------------------- markdown
def slugify(text: str, seen: dict[str, int]) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-") or "sezione"
    if slug in seen:
        seen[slug] += 1
        slug = f"{slug}-{seen[slug]}"
    else:
        seen[slug] = 0
    return slug


def render_markdown(text: str) -> tuple[str, list[tuple[int, str, str]]]:
    """Markdown → HTML, con un id su ogni h2/h3 per l'indice."""
    from markdown_it import MarkdownIt

    md = MarkdownIt("gfm-like", {"html": False, "linkify": False, "typographer": True})
    body = md.render(text)

    seen: dict[str, int] = {}
    toc: list[tuple[int, str, str]] = []

    def add_id(match: re.Match[str]) -> str:
        level, inner = int(match.group(1)), match.group(2)
        label = html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
        anchor = slugify(label, seen)
        if level <= 3:
            toc.append((level, anchor, label))
        return f'<h{level} id="{anchor}">{inner}</h{level}>'

    body = re.sub(r"<h([1-6])>(.*?)</h\1>", add_id, body, flags=re.DOTALL)
    return body, toc


def first_image(text: str) -> tuple[str, str]:
    """Prima immagine del documento: fa da copertina senza doverla indicare."""
    match = re.search(r"!\[([^\]]*)\]\(([^)\s]+)\)", text)
    if match is None:
        return "", ""
    return match.group(2), match.group(1)


def split_front_matter(text: str) -> tuple[str, str]:
    """Titolo (dall'H1) e corpo senza H1: il titolo va in copertina."""
    lines = text.splitlines()
    title = ""
    for i, line in enumerate(lines):
        if line.startswith("# "):
            title = line[2:].strip()
            del lines[i]
            break
    return title, "\n".join(lines).lstrip("\n")


def _drop_paragraph(text: str, pattern: str) -> tuple[str, str | None]:
    """Toglie il primo <p> che corrisponde a `pattern` e ne torna il contenuto."""
    match = re.search(rf"<p>({pattern})</p>", text, flags=re.DOTALL)
    if match is None:
        return text, None
    inner = match.group(1).strip()
    return text[: match.start()] + text[match.end() :], inner


def extract_cover(body: str) -> tuple[str, str, str]:
    """Il primo paragrafo e la riga di versione vanno in copertina, non nel corpo."""
    split = body.find("<h2")
    head, tail = (body[:split], body[split:]) if split != -1 else (body, "")

    head, abstract = _drop_paragraph(head, r".*?")
    head, version = _drop_paragraph(head, r"Versione:[^<]*")
    if version is None:  # nel caso la riga di versione stia dopo la prima sezione
        tail, version = _drop_paragraph(tail, r"Versione:[^<]*")

    return abstract or "", html.unescape(version or ""), (head + tail).lstrip()


# ------------------------------------------------------------------------- html
CSS = """
@page { size: A4; }
:root {
  --ink: #1b1b1f;
  --dim: #5d5d66;
  --faint: #8a8a94;
  --rule: #dcdce2;
  --soft: #f5f5f7;
  --link: #1f4e79;
}
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body {
  margin: 0;
  color: var(--ink);
  font-family: "Liberation Serif", "DejaVu Serif", Georgia, serif;
  font-size: 10.6pt;
  line-height: 1.55;
}
h1, h2, h3, h4, .sans {
  font-family: "Liberation Sans", "DejaVu Sans", system-ui, sans-serif;
}
h2 {
  margin: 9mm 0 3mm;
  padding-top: 2.4mm;
  border-top: 0.6pt solid var(--rule);
  font-size: 15pt;
  line-height: 1.2;
  break-after: avoid;
  page-break-after: avoid;
}
h3 {
  margin: 6mm 0 1.8mm;
  font-size: 11.4pt;
  break-after: avoid;
  page-break-after: avoid;
}
h4 { margin: 4mm 0 1mm; font-size: 10.4pt; break-after: avoid; }
p { margin: 0 0 2.6mm; orphans: 2; widows: 2; }
strong { color: #101014; }
a { color: var(--link); text-decoration: none; }
ul, ol { margin: 0 0 2.8mm; padding-left: 5.4mm; }
li { margin: 0 0 1.1mm; }
li > ul, li > ol { margin: 1.1mm 0 1.1mm; }
blockquote {
  margin: 0 0 3mm;
  padding: 2.4mm 3.4mm;
  background: var(--soft);
  border-left: 2.2pt solid #c9c9d2;
  color: #3d3d45;
}
blockquote p:last-child { margin-bottom: 0; }
code {
  font-family: "DejaVu Sans Mono", monospace;
  font-size: 8.9pt;
  background: var(--soft);
  padding: 0.2mm 1mm;
  border-radius: 1mm;
}
pre {
  margin: 0 0 3mm;
  padding: 3mm 3.4mm;
  background: var(--soft);
  border-left: 2.2pt solid #c9c9d2;
  border-radius: 0 1.5mm 1.5mm 0;
  font-size: 8.6pt;
  line-height: 1.42;
  white-space: pre-wrap;
  word-break: break-word;
  break-inside: avoid;
}
pre code { background: none; padding: 0; font-size: inherit; }
hr { margin: 6mm 0; border: 0; border-top: 0.6pt solid var(--rule); }

table {
  width: 100%;
  margin: 0 0 4mm;
  border-collapse: collapse;
  font-size: 8.9pt;
  line-height: 1.36;
}
th, td {
  padding: 1.6mm 2.2mm;
  border-bottom: 0.5pt solid var(--rule);
  text-align: left;
  vertical-align: top;
}
th {
  background: var(--soft);
  font-family: "Liberation Sans", sans-serif;
  font-size: 8.3pt;
  font-weight: 600;
  letter-spacing: 0.02em;
}
tr { break-inside: avoid; page-break-inside: avoid; }
thead { display: table-header-group; }
table code { font-size: 8.2pt; }

img {
  max-width: 100%;
  border: 0.6pt solid var(--rule);
  border-radius: 1.6mm;
}
p:has(> img:only-child) {
  margin: 3mm 0 1.6mm;
  break-inside: avoid;
  page-break-inside: avoid;
}
p:has(> em:only-child) {
  margin: 0 0 4mm;
  font-size: 9pt;
  line-height: 1.45;
  color: var(--dim);
}
p:has(> em:only-child) em { font-style: italic; }

/* ------------------------------------------------------------------ copertina */
.cover { break-after: page; page-break-after: always; }
.cover .eyebrow {
  font-family: "Liberation Sans", sans-serif;
  font-size: 8.6pt;
  letter-spacing: 0.22em;
  text-transform: uppercase;
  color: var(--faint);
}
.cover-title {
  margin: 6mm 0 0;
  font-size: 27pt;
  line-height: 1.14;
  letter-spacing: -0.015em;
  max-width: 15ch;
}
.cover .abstract {
  margin: 7mm 0 0;
  max-width: 62ch;
  font-size: 11.6pt;
  line-height: 1.5;
  color: #35353d;
}
.cover .meta {
  margin: 6mm 0 0;
  padding-top: 3mm;
  border-top: 0.6pt solid var(--rule);
  font-family: "Liberation Sans", sans-serif;
  font-size: 8.8pt;
  color: var(--dim);
}
.cover figure { margin: 9mm 0 0; }
.cover figcaption {
  margin-top: 2.2mm;
  font-size: 8.6pt;
  color: var(--faint);
}

/* --------------------------------------------------------------------- indice */
.toc { break-after: page; page-break-after: always; }
.toc-title {
  margin-top: 0;
  border-top: 0;
  padding-top: 0;
  font-size: 13pt;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--dim);
  font-family: "Liberation Sans", sans-serif;
  font-weight: 700;
  margin: 0 0 4mm;
}
.toc ol { list-style: none; margin: 0; padding: 0; }
.toc li { margin: 0; }
.toc li.lvl3 { margin-left: 6mm; }
.toc a { color: var(--ink); }
.toc .lvl2 > a {
  display: block;
  padding: 1.5mm 0;
  border-bottom: 0.4pt solid #eeeef2;
  font-family: "Liberation Sans", sans-serif;
  font-size: 9.8pt;
}
.toc .lvl3 > a {
  display: block;
  padding: 0.9mm 0;
  font-size: 9.2pt;
  color: var(--dim);
}
"""


def build_html(*, title: str, abstract: str, version: str,
               body: str, toc: list[tuple[int, str, str]], cover_image: Path | None,
               cover_caption: str, base: Path) -> str:
    toc_html = ""
    if toc:
        items = "".join(
            f'<li class="lvl{lvl}"><a href="#{anchor}">{html.escape(label)}</a></li>'
            for lvl, anchor, label in toc
        )
        toc_html = f'<section class="toc"><div class="toc-title">indice</div><ol>{items}</ol></section>'

    figure = ""
    if cover_image is not None:
        figure = (
            f'<figure><img src="{html.escape(str(cover_image))}" alt="">'
            f"<figcaption>{html.escape(cover_caption)}</figcaption></figure>"
        )

    meta = version or ""
    return f"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="utf-8">
<title>{html.escape(title)}</title>
<base href="file://{base}/">
<style>{CSS}</style>
</head>
<body>
<section class="cover">
  <div class="eyebrow">voce immersiva · guida</div>
  <div class="cover-title">{html.escape(title)}</div>
  <p class="abstract">{abstract}</p>
  <p class="meta">{html.escape(meta)}</p>
  {figure}
</section>
{toc_html}
<main>
{body}
</main>
</body>
</html>
"""


# ----------------------------------------------------------------------- chrome
def find_chromium() -> str:
    for name in CHROMIUM_CANDIDATES:
        path = shutil.which(name)
        if path:
            return path
    raise SystemExit("chromium non trovato nel PATH: installalo o passa --chromium")


def _devtools_target(port: int) -> str | None:
    for _ in range(150):
        try:
            listing = json.loads(
                urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=1).read()
            )
        except Exception:
            listing = []
        pages = [t for t in listing if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
        if pages:
            return pages[0]["webSocketDebuggerUrl"]
        time.sleep(0.1)
    return None


async def _print_pdf(ws_url: str, out: Path, footer: str) -> None:
    import websockets

    async with websockets.connect(ws_url, max_size=200 * 1024 * 1024) as ws:
        seq = 0

        async def call(method: str, params: dict | None = None) -> dict:
            nonlocal seq
            seq += 1
            await ws.send(json.dumps({"id": seq, "method": method, "params": params or {}}))
            while True:
                message = json.loads(await ws.recv())
                if message.get("id") == seq:
                    if "error" in message:
                        raise RuntimeError(f"{method}: {message['error']}")
                    return message.get("result", {})

        await call("Page.enable")
        for _ in range(80):
            state = await call(
                "Runtime.evaluate",
                {"expression": "document.readyState", "returnByValue": True},
            )
            if state.get("result", {}).get("value") == "complete":
                break
            await asyncio.sleep(0.15)
        # le immagini locali sono gia' decodificate, i font no: un attimo
        await asyncio.sleep(0.5)

        result = await call(
            "Page.printToPDF",
            {
                "printBackground": True,
                "paperWidth": A4[0],
                "paperHeight": A4[1],
                "marginTop": MARGIN["top"],
                "marginBottom": MARGIN["bottom"],
                "marginLeft": MARGIN["left"],
                "marginRight": MARGIN["right"],
                "displayHeaderFooter": True,
                "headerTemplate": "<div></div>",
                "footerTemplate": footer,
                "generateDocumentOutline": True,
                "preferCSSPageSize": False,
            },
        )
    out.write_bytes(base64.b64decode(result["data"]))


def print_via_devtools(chrome: str, url: str, out: Path, footer: str) -> bool:
    try:
        import websockets  # noqa: F401  (solo per sapere se la strada e' percorribile)
    except ImportError:
        return False

    profile = tempfile.mkdtemp(prefix="voce-pdf-")
    proc = subprocess.Popen(
        [
            chrome, "--headless=new", "--no-sandbox", "--disable-gpu",
            "--remote-debugging-port=0", f"--user-data-dir={profile}",
            "--no-first-run", "--no-default-browser-check", "--hide-scrollbars",
            url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        port_file = Path(profile) / "DevToolsActivePort"
        for _ in range(150):
            if port_file.exists() and port_file.read_text().strip():
                break
            time.sleep(0.1)
        if not port_file.exists():
            return False

        target = _devtools_target(int(port_file.read_text().split()[0]))
        if target is None:
            return False

        asyncio.run(_print_pdf(target, out, footer))
        return True
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)


def print_via_cli(chrome: str, url: str, out: Path) -> None:
    """Ripiego: PDF corretto, ma senza numeri di pagina né segnalibri."""
    subprocess.run(
        [
            chrome, "--headless=new", "--no-sandbox", "--disable-gpu",
            "--no-pdf-header-footer", f"--print-to-pdf={out}", url,
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Markdown → PDF impaginato (A4).")
    parser.add_argument("source", type=Path, help="file .md da convertire")
    parser.add_argument("-o", "--out", type=Path, default=None, help="PDF di uscita")
    parser.add_argument("--cover-image", default=None,
                        help="immagine di copertina, relativa al file .md (default: la prima del documento)")
    parser.add_argument("--cover-caption", default="",
                        help="didascalia di copertina (default: il testo alternativo dell'immagine)")
    parser.add_argument("--chromium", default=None, help="percorso del browser")
    args = parser.parse_args(argv)

    source = args.source.resolve()
    if not source.exists():
        raise SystemExit(f"non trovo {source}")
    out = (args.out or source.with_suffix(".pdf")).resolve()
    base = source.parent

    raw = source.read_text("utf-8")
    title, rest = split_front_matter(raw)
    body, toc = render_markdown(rest)
    abstract, version, body = extract_cover(body)

    auto_image, auto_caption = first_image(raw)
    cover_src, cover_caption = (args.cover_image or auto_image), (args.cover_caption or auto_caption)
    cover_image = Path(cover_src) if (cover_src and (base / cover_src).exists()) else None
    html_path = base / f".{source.stem}.print.html"
    html_path.write_text(
        build_html(
            title=title or source.stem,
            abstract=abstract,
            version=version,
            body=body,
            toc=toc,
            cover_image=cover_image,
            cover_caption=cover_caption,
            base=base,
        ),
        "utf-8",
    )

    short = re.sub(r"\s+", " ", title)[:58]
    footer = (
        '<div style="width:100%;padding:0 0.72in;font-family:Liberation Sans,Arial,sans-serif;'
        'font-size:7.6pt;color:#8a8a94;display:flex;justify-content:space-between;">'
        f"<span>{html.escape(short)}</span>"
        '<span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>'
    )

    chrome = args.chromium or find_chromium()
    url = f"file://{html_path}"
    try:
        ok = print_via_devtools(chrome, url, out, footer)
        if not ok:
            print("  (websockets assente o DevTools non raggiungibile: ripiego su --print-to-pdf)")
            print_via_cli(chrome, url, out)
    finally:
        html_path.unlink(missing_ok=True)

    size = out.stat().st_size / 1024
    print(f"  PDF    {out}")
    print(f"  peso   {size:.0f} KB   voci d'indice: {len(toc)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
