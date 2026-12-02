#!/usr/bin/env python3
"""Check that skill files do not reference skills they must not name.

Rule A: no skill file names a current skill of another plugin. The foreign names come
from the "Skills" group of each foreign skills.sh.json passed with --foreign; the
"Deprecated" group does not count.
Rule B: an isolated skill (--isolated) names no other skill at all, its own plugin's
included.

An exception is a named pair, --allow SKILL:NAME: SKILL may still name NAME. It is a
temporary waiver for a known dependency and always carries a tracking issue in CI.

Only reference forms count: a backtick span that starts with the name (optionally after
/ or $, with an optional plugin namespace as in /plugin:<name>), /<name> and $<name> (also
with a namespace) after whitespace or punctuation, skills/<name>, ../<name>/,
in non-Markdown files a quoted string equal to the name, and in a Markdown fenced block a
hyphenated name as a standalone token. Plain prose words such as
debug or verify are not references. CHANGELOG.md files are history and are skipped.
"""
import argparse
import json
import re
import sys
from pathlib import Path

SKIP_NAMES = {'CHANGELOG.md', 'LICENSE'}
# A state path under ~/.sentimony/<name>/ names a data directory, not a skill.
STATE_PREFIX = '.sentimony'


def skills_group(path):
    data = json.loads(Path(path).read_text('utf-8'))
    for group in data.get('groupings', []):
        if group.get('title') == 'Skills':
            skills = group.get('skills')
            # An empty or malformed catalog would silently disable rule A for that plugin.
            if not isinstance(skills, list) or not skills or not all(isinstance(s, str) and s for s in skills):
                raise ValueError(f'{path}: "Skills" group has no skill names')
            return list(skills)
    raise ValueError(f'{path}: no "Skills" group')


def own_skills(root):
    return sorted(p.parent.name for p in (root / 'skills').glob('*/SKILL.md'))


def patterns(name, markdown):
    n = re.escape(name)
    edge = r'(?![A-Za-z0-9_-])'
    ns = r'(?:[A-Za-z0-9_-]+:)?'
    forms = [
        r'`(?:[/$]' + ns + r')?' + n + r'(?:[ \t\[][^`\n]*)?`',
        r'(?:^|(?<=[\s(\[{"\'>,;:|=*_]))[/$]' + ns + n + edge,
        r'(?<![A-Za-z0-9_.-])skills/' + n + edge,
        r'\.\./' + n + r'/',
        r'\[' + n + r'\]\(',
    ]
    if not markdown:
        forms.append(r'([\'"])' + n + r'\1')
    return [re.compile(form, re.MULTILINE) for form in forms]


FENCE = re.compile(r'^[ \t]*(`{3,}|~{3,})[^\n]*\n(.*?)^[ \t]*\1[ \t]*$', re.MULTILINE | re.DOTALL)


def fenced_hits(text, name):
    """A hyphenated name as a standalone token inside a fenced block: not a prose word."""
    if '-' not in name:
        return []
    token = re.compile(r'(?<![A-Za-z0-9_./~-])' + re.escape(name) + r'(?![A-Za-z0-9_-])')
    hits = []
    for block in FENCE.finditer(text):
        for match in token.finditer(block.group(2)):
            hits.append((block.start(2) + match.start(), match.group(0)))
    return hits


def scan_file(path, names):
    text = path.read_text('utf-8', errors='replace')
    markdown = path.suffix == '.md'
    hits = []
    for name in names:
        if markdown:
            for start, found in fenced_hits(text, name):
                hits.append((text.count('\n', 0, start) + 1, name, found))
        for pattern in patterns(name, markdown):
            for match in pattern.finditer(text):
                if text[max(0, match.start() - len(STATE_PREFIX)):match.start()] == STATE_PREFIX:
                    continue
                line = text.count('\n', 0, match.start()) + 1
                hits.append((line, name, match.group(0)))
    return sorted(set(hits))


def skill_files(root, skill):
    for path in sorted((root / 'skills' / skill).rglob('*')):
        if path.is_file() and path.name not in SKIP_NAMES and '__pycache__' not in path.parts:
            yield path


def check(root, foreign, isolated, allowed=frozenset()):
    own = own_skills(root)
    errors = []
    for skill in own:
        names = set(foreign) - {skill}
        if skill in isolated:
            names |= set(own) - {skill}
        names -= {name for owner, name in allowed if owner == skill}
        for path in skill_files(root, skill):
            for line, name, text in scan_file(path, sorted(names)):
                kind = 'B' if name in own else 'A'
                errors.append(f'{path.relative_to(root)}:{line}: rule {kind}: names `{name}` ({text.strip()})')
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--root', default='.', type=Path)
    parser.add_argument('--foreign', action='append', default=[], help='skills.sh.json of another plugin')
    parser.add_argument('--isolated', action='append', default=[], help='skill that names no other skill')
    parser.add_argument('--allow', action='append', default=[], metavar='SKILL:NAME',
                        help='temporary waiver: SKILL may name NAME')
    args = parser.parse_args(argv)
    root = args.root.resolve()
    foreign = sorted({name for path in args.foreign for name in skills_group(path)} - set(own_skills(root)))
    missing = [s for s in args.isolated if not (root / 'skills' / s / 'SKILL.md').is_file()]
    if missing:
        print('unknown isolated skill: ' + ', '.join(missing), file=sys.stderr)
        return 2
    allowed = set()
    for pair in args.allow:
        owner, _, name = pair.partition(':')
        if not owner or not name or not (root / 'skills' / owner / 'SKILL.md').is_file():
            print(f'bad --allow: {pair}', file=sys.stderr)
            return 2
        allowed.add((owner, name))
    errors = check(root, foreign, set(args.isolated), allowed)
    for error in errors:
        print(error)
    print(f'{len(errors)} reference(s) found', file=sys.stderr)
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
