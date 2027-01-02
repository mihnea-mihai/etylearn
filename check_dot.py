"""Validate Graphviz DOT files and Markdown diagram references."""
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from urllib.parse import unquote

# Same discovery as etylearn.find_dot (kept inline so this script stays
# standalone): PATH first, then well-known install locations.
_DOT_FALLBACK_PATHS = (
    r'C:\Program Files\Graphviz\bin\dot.exe',
    r'C:\Program Files (x86)\Graphviz\bin\dot.exe',
    '/usr/bin/dot',
    '/usr/local/bin/dot',
    '/opt/homebrew/bin/dot',
)


def _find_dot():
    found = shutil.which('dot')
    if not found:
        for path in _DOT_FALLBACK_PATHS:
            if os.path.exists(path):
                found = path
                break
    return found or 'dot'


def check(path):
    problems = []
    svg_markup = None
    if path.lower().endswith('.md'):
        try:
            with open(path, encoding='utf-8') as f:
                text = f.read().split('## Root entry JSON', 1)[0]
        except OSError as exc:
            print(f'{path}: cannot read Markdown: {exc}')
            return False
        dot_blocks = re.findall(
            r'^```dot[ \t]*\r?\n(.*?)^```[ \t]*\r?$', text,
            flags=re.DOTALL | re.IGNORECASE | re.MULTILINE)
        svg_blocks = re.findall(
            r'<svg\b.*?</svg>', text, flags=re.DOTALL | re.IGNORECASE)
        svg_links = re.findall(
            r'!\[[^]]*\]\(https://raw\.githubusercontent\.com/'
            r'mihnea-mihai/etylearn/main/examples/data/([^)]+\.svg)\)', text)
        if len(dot_blocks) != 1:
            problems.append(f'expected exactly one DOT fence, found {len(dot_blocks)}')
        diagram_count = len(svg_blocks) + len(svg_links)
        if diagram_count != 1:
            problems.append(
                'expected exactly one inline SVG or absolute data SVG image, '
                f'found {diagram_count}')
        if problems:
            for problem in problems:
                print(f'{path}: {problem}')
            return False
        dot_source = dot_blocks[0]
        if svg_blocks:
            svg_markup = svg_blocks[0]
        else:
            svg_path = os.path.join(
                os.path.dirname(path), 'data', unquote(svg_links[0]))
            try:
                with open(svg_path, encoding='utf-8') as f:
                    svg_markup = f.read()
            except OSError as exc:
                print(f'{path}: cannot read linked SVG {svg_path}: {exc}')
                return False
    elif path.lower().endswith('.dot'):
        try:
            with open(path, encoding='utf-8') as f:
                dot_source = f.read()
        except OSError as exc:
            print(f'{path}: cannot read DOT source: {exc}')
            return False
    else:
        print(f'{path}: expected a .dot or .md file')
        return False
    try:
        result = subprocess.run(
            [_find_dot(), '-Tsvg'], input=dot_source, capture_output=True,
            text=True, encoding='utf-8')
    except FileNotFoundError:
        print(f'{path}: Graphviz dot executable not found on PATH '
              'or in a well-known install location')
        return False
    except OSError as exc:
        print(f'{path}: cannot execute Graphviz dot: {exc}')
        return False
    if result.returncode:
        problems.append('DOT validation failed: ' + result.stderr.strip())
    if svg_markup is not None:
        try:
            root = ET.fromstring(svg_markup)
            if root.tag.rsplit('}', 1)[-1] != 'svg':
                problems.append('SVG root element is not SVG')
        except ET.ParseError as exc:
            problems.append(f'cannot parse SVG: {exc}')
    status = 'OK' if not problems else 'PROBLEMS'
    print(f'{path}: Graphviz {status}')
    for problem in problems:
        print(f'  {problem}')
    return not problems


def main():
    if len(sys.argv) < 2:
        print(f'usage: {sys.argv[0]} FILE.dot|FILE.md [...]', file=sys.stderr)
        return 2
    results = [check(path) for path in sys.argv[1:]]
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.exit(main())
