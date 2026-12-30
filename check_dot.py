"""Validate Graphviz DOT files and generated Markdown/SVG examples."""
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET


def check(path):
    problems = []
    dot_path = path
    svg_path = None
    if path.lower().endswith('.md'):
        with open(path, encoding='utf-8') as f:
            text = f.read().split('## Root entry JSON', 1)[0]
        dot_links = re.findall(
            r'\[Graphviz DOT source\]\(([^)]+\.dot)\)', text)
        svg_images = re.findall(r'!\[[^]]*\]\(([^)]+\.svg)\)', text)
        if len(dot_links) != 1:
            problems.append(f'expected exactly one DOT source link, found {len(dot_links)}')
        if len(svg_images) != 1:
            problems.append(f'expected exactly one SVG image, found {len(svg_images)}')
        if problems:
            for problem in problems:
                print(f'{path}: {problem}')
            return False
        dot_path = os.path.join(os.path.dirname(path), dot_links[0])
        svg_path = os.path.join(os.path.dirname(path), svg_images[0])
    elif not path.lower().endswith('.dot'):
        print(f'{path}: expected a .dot or .md file')
        return False
    try:
        with open(dot_path, encoding='utf-8') as f:
            dot_source = f.read()
    except OSError as exc:
        print(f'{path}: cannot read {dot_path}: {exc}')
        return False
    try:
        result = subprocess.run(
            ['dot', '-Tsvg'], input=dot_source, capture_output=True,
            text=True, encoding='utf-8')
    except FileNotFoundError:
        print(f'{path}: Graphviz dot executable not found on PATH')
        return False
    if result.returncode:
        problems.append('DOT validation failed: ' + result.stderr.strip())
    if svg_path is not None:
        try:
            root = ET.parse(svg_path).getroot()
            if root.tag.rsplit('}', 1)[-1] != 'svg':
                problems.append(f'{svg_path}: root element is not SVG')
        except (OSError, ET.ParseError) as exc:
            problems.append(f'cannot parse {svg_path}: {exc}')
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
