"""Export the entire book to PDF from the Markdown sources in docs/.

Pipeline: pandoc (Markdown -> HTML) -> headless Chrome (HTML -> PDF).
"""
from pathlib import Path
import base64
import json
import re
import shutil
import subprocess
import tempfile
import urllib.parse

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / 'docs'
DIST = ROOT / 'dist'

CSS = """
@page {
    size: A4;
    margin: 2.5cm 2cm;
    @bottom-center {
        content: counter(page);
        font-size: 9pt;
        color: #666;
    }
}

body {
    font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei",
                 "WenQuanYi Micro Hei", sans-serif;
    line-height: 1.7;
    color: #333;
}

.cover {
    page-break-after: always;
    text-align: center;
    padding-top: 40%;
}

.cover h1 {
    font-size: 32pt;
    margin-bottom: 20pt;
}

.cover .subtitle {
    font-size: 14pt;
    color: #666;
}

h1 {
    font-size: 22pt;
    page-break-before: always;
    margin-top: 0;
    margin-bottom: 12pt;
}

h2 {
    font-size: 16pt;
    margin-top: 18pt;
    margin-bottom: 10pt;
}

h3 {
    font-size: 13pt;
    margin-top: 14pt;
    margin-bottom: 8pt;
}

img {
    max-width: 100%;
    height: auto;
    margin: 12pt 0;
}

table {
    border-collapse: collapse;
    width: 100%;
    margin: 12pt 0;
    font-size: 10pt;
}

th, td {
    border: 1px solid #ddd;
    padding: 6pt 8pt;
    text-align: left;
}

th {
    background-color: #f5f5f5;
    font-weight: 600;
}

code {
    font-family: "SF Mono", "Monaco", "Inconsolata", "Courier New", monospace;
    font-size: 9pt;
    background-color: #f5f5f5;
    padding: 1pt 3pt;
    border-radius: 2pt;
}

pre {
    background-color: #f5f5f5;
    padding: 10pt;
    border-radius: 4pt;
    overflow-x: auto;
    font-size: 9pt;
    line-height: 1.5;
}

pre code {
    background-color: transparent;
    padding: 0;
}

blockquote {
    margin: 12pt 0;
    padding-left: 12pt;
    border-left: 3pt solid #ddd;
    color: #666;
}

hr {
    border: none;
    border-top: 1px solid #ddd;
    margin: 18pt 0;
}
"""


def find_browser():
    """Locate a Chrome/Chromium binary capable of headless PDF printing."""
    candidates = [
        # macOS
        '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
        '/Applications/Chromium.app/Contents/MacOS/Chromium',
        # Linux
        '/usr/bin/google-chrome',
        '/usr/bin/google-chrome-stable',
        '/usr/bin/chromium',
        '/usr/bin/chromium-browser',
        # Windows
        r'C:\Program Files\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
    ]
    for path in candidates:
        if Path(path).exists():
            return path
    # Fall back to PATH
    for name in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser'):
        found = shutil.which(name)
        if found:
            return found
    return None


MIME_TYPES = {
    '.svg': 'image/svg+xml',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.gif': 'image/gif',
    '.webp': 'image/webp',
}


def inline_images(content, md_files):
    """Rewrite relative image paths as base64 data URIs."""

    def repl(m):
        quote, src = m.group(1), m.group(2)
        if '://' in src or src.startswith('data:'):
            return m.group(0)
        for md in md_files:
            path = (md.parent / urllib.parse.unquote(src)).resolve()
            if path.is_file():
                mime = MIME_TYPES.get(path.suffix.lower(), 'application/octet-stream')
                data = base64.b64encode(path.read_bytes()).decode('ascii')
                return m.group(0).replace(
                    f'{quote}{src}{quote}', f'{quote}data:{mime};base64,{data}{quote}', 1)
        return m.group(0)

    return re.sub(r'<img\b[^>]*\bsrc=(["\'])(.*?)\1', repl, content, flags=re.IGNORECASE)


def markdown_to_html(md_files, lang):
    """Combine Markdown files into a single HTML document with cover and TOC."""
    # Build cover page
    title = 'How-Agentic：从零开始设计智能体' if lang == 'zh' else 'How-Agentic: Designing an AI Agent from Scratch'
    subtitle = '中文' if lang == 'zh' else 'English'
    
    cover_html = f"""
    <div class="cover">
        <h1>{title}</h1>
        <p class="subtitle">{subtitle}</p>
    </div>
    """
    
    # Convert markdown to HTML
    cmd = ['pandoc'] + [str(f) for f in md_files] + [
        '--from', 'markdown',
        '--to', 'html5',
        '--standalone',
        '--toc',
        '--toc-depth=2',
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    if result.returncode != 0:
        raise RuntimeError(f'pandoc failed: {result.stderr}')
    
    # Extract body content (without html/head tags)
    body_match = re.search(r'<body[^>]*>(.*?)</body>', result.stdout, re.DOTALL)
    if body_match:
        content = body_match.group(1)
    else:
        content = result.stdout

    # Inline images so the PDF does not depend on relative file paths
    content = inline_images(content, md_files)

    # Build complete HTML document
    html = f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<title>{title}</title>
<style>
{CSS}
</style>
</head>
<body>
{cover_html}
{content}
</body>
</html>"""
    
    return html


def html_to_pdf(html_content, output_path):
    """Render HTML to PDF using a headless browser."""
    browser = find_browser()
    if not browser:
        raise RuntimeError(
            'No Chrome/Chromium found. Install Chrome or Chromium to use PDF export.'
        )

    with tempfile.NamedTemporaryFile(mode='w', suffix='.html', delete=False, encoding='utf-8') as f:
        f.write(html_content)
        tmp_html = f.name

    try:
        cmd = [
            browser,
            '--headless',
            '--disable-gpu',
            '--no-sandbox',
            '--no-pdf-header-footer',
            f'--print-to-pdf={output_path}',
            tmp_html,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0:
            raise RuntimeError(f'Browser failed: {result.stderr}')
    finally:
        Path(tmp_html).unlink(missing_ok=True)


def build_language(lang, pages, output_dir):
    """Build PDF for a specific language."""
    lang_dir = DOCS / lang
    if not lang_dir.is_dir():
        raise ValueError(f'Language directory not found: {lang_dir}')

    # Collect markdown files in the order specified by site.json
    md_files = []
    for page in pages:
        file_path = DOCS / page['file']
        if file_path.is_file():
            md_files.append(file_path)

    if not md_files:
        raise ValueError(f'No markdown files found for language: {lang}')

    print(f'Building PDF for {lang} ({len(md_files)} pages)...')

    # Combine all markdown into a single HTML document
    html_content = markdown_to_html(md_files, lang)

    # Render to PDF
    output_path = output_dir / f'{lang}.pdf'
    output_path.parent.mkdir(parents=True, exist_ok=True)

    html_to_pdf(html_content, str(output_path))

    if not output_path.is_file():
        raise RuntimeError(f'PDF was not created: {output_path}')

    size = output_path.stat().st_size
    print(f'  Built {output_path.name} ({size // 1024} KB)')


def main():
    config = json.loads((ROOT / 'site.json').read_text(encoding='utf-8'))

    # Determine which languages to build
    languages = [lang for lang, s in config['languages'].items() if s['published']]
    if not languages:
        print('No published languages found.')
        return

    # Filter pages by language
    for lang in languages:
        pages = [p for p in config['pages'] if p['file'].startswith(lang + '/')]
        if pages:
            build_language(lang, pages, DIST)

    print(f'\nPDF built: {DIST}')


if __name__ == '__main__':
    main()