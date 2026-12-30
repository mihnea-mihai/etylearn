"""Validate Graphviz DOT files and self-contained Markdown examples."""
import re
import subprocess
import sys
import xml.etree.ElementTree as ET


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
        if len(dot_blocks) != 1:
            problems.append(f'expected exactly one DOT fence, found {len(dot_blocks)}')
        if len(svg_blocks) != 1:
            problems.append(f'expected exactly one inline SVG, found {len(svg_blocks)}')
        if problems:
            for problem in problems:
                print(f'{path}: {problem}')
            return False
        dot_source = dot_blocks[0]
        svg_markup = svg_blocks[0]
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
            ['dot', '-Tsvg'], input=dot_source, capture_output=True,
            text=True, encoding='utf-8')
    except FileNotFoundError:
        print(f'{path}: Graphviz dot executable not found on PATH')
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
                problems.append('inline root element is not SVG')
        except ET.ParseError as exc:
            problems.append(f'cannot parse inline SVG: {exc}')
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
