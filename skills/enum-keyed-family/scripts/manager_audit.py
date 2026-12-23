#!/usr/bin/env python3
"""Audit a C++ tree for the "manager + enum + common base" architecture.

Deterministic, dependency-free, sub-second, and cheap on context. One section per signal of
the SKILL.md audit checklist:

  1  manager candidates: an accessor keyed by an enum declared in the tree. A `table` candidate
     returns a base class whose subclasses live in the tree; `text by enum` is the shape SKILL.md
     says to replace with a table. `headerImports` counts family subclasses this header includes
     (checklist 1: should be 0 - they belong in the implementation file).
  2  downcast sites, per target and per file: one target cast in >=2 files is the leak (2).
  3  repeated per-item handlers (`onXxxAdded/Removed/Renamed`) (3).
  4  same-name members across sibling subclasses, minus the base's pure virtuals and framework
     overrides (5).
  5  ownership smells: a keyed accessor returning a raw pointer, a slot handed out by
     reference (7).

C++ spellings only; in other languages search the equivalents by hand.

Usage:
  python3 scripts/manager_audit.py --root <source root>
  python3 scripts/manager_audit.py --root <source root> --json
  python3 scripts/manager_audit.py --root <source root> --min-group 4 --all-casts
"""

import argparse
import json
import os
import re
import sys

ENUM_DECL = re.compile(r'\benum\s+class\s+(\w+)')
INCLUDE = re.compile(r'^\s*#\s*include\s*[<"]([^">]+)[">]')
# [ret] name(Key param, ...) - by value, pointer or reference; the return type is captured whole,
# so `std::shared_ptr<XBase> get(XKind)` and `const char* text(XKind)` both match.
ACCESSOR = re.compile(
    r'^[ \t]*(?:(?P<ret>[\w:<>,\*& \t]+?)\s+)?(?P<name>[A-Za-z_]\w*)\s*\(\s*'
    r'(?P<key>[\w:]+)\s+(?P<param>[A-Za-z_]\w*)\s*[,)]')
# static XxxManager& getSingleXxxManager() / static XxxManager* getSingleXxxManager()
STATIC_ACCESSOR = re.compile(r'^\s*static\s+([\w:]+)\s*([&*])\s*(\w+)\s*\(\s*\)')
DOWNCast = re.compile(r'\b(static_cast|dynamic_cast|reinterpret_cast|const_cast|'
                      r'static_pointer_cast|dynamic_pointer_cast|const_pointer_cast|'
                      r'reinterpret_pointer_cast)\s*<\s*([\w:]+)\s*[*&]?\s*>')
HANDLER = re.compile(r'\b(\w+)::(on(\w+?)(Added|Removed|Renamed))\s*\(')
CLASS_DECL = re.compile(r'^\s*(?:class|struct)\s+(\w+)\b')
BASE_ACCESS = re.compile(r'^(?:public|protected|private|virtual)\s+')
REGISTRY_BASE = re.compile(r'\bRegistry\s*<\s*([\w:]+)\s*,\s*([\w:]+)\s*>')
SIG_NAME = re.compile(r'([A-Za-z_]\w*)\s*$')
PURE_DECL = re.compile(r'([A-Za-z_]\w*)\s*\([^;{}]*\)\s*(?:const\s*)?(?:noexcept\s*)?'
                       r'(?:override\s*)?=\s*0')
KEYWORDS = {'if', 'for', 'while', 'switch', 'catch', 'return', 'sizeof', 'else', 'do', 'case',
            'new', 'delete'}
# Overrides of the framework's own virtuals, and uic-generated ones: shared by construction.
FRAMEWORK_VIRTUALS = {
    'eventFilter', 'showEvent', 'hideEvent', 'resizeEvent', 'paintEvent', 'closeEvent',
    'changeEvent', 'keyPressEvent', 'keyReleaseEvent', 'mousePressEvent', 'mouseReleaseEvent',
    'mouseMoveEvent', 'wheelEvent', 'focusInEvent', 'focusOutEvent', 'enterEvent', 'leaveEvent',
    'contextMenuEvent', 'dragEnterEvent', 'dragMoveEvent', 'dropEvent', 'timerEvent',
    'childEvent', 'customEvent', 'inputMethodEvent', 'connectNotify', 'disconnectNotify',
    'sizeHint', 'minimumSizeHint', 'heightForWidth', 'hasHeightForWidth', 'paintEngine',
    'initPainter', 'setupUi', 'setupViews', 'tr', 'trUtf8', 'qt_metacall', 'qt_metacast',
}

SKIP_DIRS = {'build', 'build_linux', 'build_win64', 'build_cov', 'out', 'dist', 'target',
             'thirdparty', 'third_party', 'vendor', 'external', '.git', 'node_modules',
             'Testing', '__pycache__'}


def walk(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            if name.endswith(('.h', '.hpp', '.cpp', '.cc')):
                yield os.path.join(dirpath, name)


def read(path):
    with open(path, encoding='utf-8', errors='replace') as handle:
        return handle.readlines()


def split_top_level(text):
    """Split a comma-separated C++ list while ignoring commas inside `<...>` or `(...)`."""
    parts = []
    cur = []
    angle = 0
    paren = 0
    for ch in text:
        if ch == '<':
            angle += 1
        elif ch == '>' and angle > 0:
            angle -= 1
        elif ch == '(':
            paren += 1
        elif ch == ')' and paren > 0:
            paren -= 1
        elif ch == ',' and angle == 0 and paren == 0:
            parts.append(''.join(cur).strip())
            cur = []
            continue
        cur.append(ch)
    tail = ''.join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def parse_bases(header_text):
    """Extract base class short names and any `Registry<Base, Kind>` templates from a class header."""
    if ':' not in header_text:
        return [], []
    spec = header_text.split(':', 1)[1]
    bases = []
    registries = []
    for item in split_top_level(spec):
        reg = REGISTRY_BASE.search(item)
        if reg:
            registries.append((reg.group(1).split('::')[-1], reg.group(2).split('::')[-1]))
        cleaned = item
        while True:
            nxt = BASE_ACCESS.sub('', cleaned).strip()
            if nxt == cleaned:
                break
            cleaned = nxt
        base_name = cleaned.split('<', 1)[0].strip().split('::')[-1]
        if base_name:
            bases.append(base_name)
    return bases, registries


def class_blocks(lines):
    """(name, bases, registries, body lines) for every class/struct definition in one file.

    The body is what makes member names class-scoped: scanning the whole file would attribute
    every method in it to every class declared there (a sibling comparison full of false hits).
    """
    blocks = []
    index = 0
    while index < len(lines):
        match = CLASS_DECL.match(lines[index])
        if not match:
            index += 1
            continue
        name = match.group(1)
        depth = 0
        started = False
        header_parts = []
        body = []
        end = index
        for cursor in range(index, len(lines)):
            line = lines[cursor]
            if not started and ';' in line and '{' not in line:
                end = cursor
                break
            if not started:
                if '{' in line:
                    header_parts.append(line.split('{', 1)[0])
                else:
                    header_parts.append(line.strip())
            started = started or '{' in line
            depth += line.count('{') - line.count('}')
            body.append(line)
            end = cursor
            if started and depth <= 0:
                break
        if started and body:
            bases, registries = parse_bases(' '.join(header_parts))
            blocks.append((name, bases, registries, body))
        index = end + 1
    return blocks


def method_names(body, cls):
    """Candidate method names a class body declares (heuristic: identifier before the `(`).

    Signals are skipped - Qt declares one per event, so they are shared by construction, not
    duplication to extract. Multi-line signatures, inline bodies, templates and macros are skipped
    too; the result is a hint list, so confirm the bodies really do the same thing before pulling up.
    """
    names = set()
    prev = ''
    signals = False
    depth = 0
    for line in body:
        depth_before = depth
        depth += line.count('{') - line.count('}')
        if depth_before != 1:
            continue
        s = line.strip()
        if not s or s.startswith(('//', '*', '/*', '#')):
            continue
        if s.startswith(('signals:', 'Q_SIGNALS:')):
            signals = True
            s = s.split(':', 1)[1].strip()
            if not s:
                continue
        elif s.startswith(('public:', 'protected:', 'private:', 'slots:', 'public slots:',
                           'protected slots:', 'private slots:', 'Q_SLOTS:')):
            signals = False
            continue
        continuation = prev.endswith((',', '('))
        prev = s
        if continuation or '(' not in s:
            continue
        if s.startswith(('using ', 'typedef ', 'friend ', 'enum ')):
            continue
        head = s.split('(')[0]
        if '=' in head:
            head = head.split('=')[0]
        if '<' in head or '>' in head:
            continue
        tokens = head.split()
        if not tokens or tokens[0] in KEYWORDS:
            continue
        match = SIG_NAME.search(head)
        if not match:
            continue
        name = match.group(1)
        if name in KEYWORDS or name.startswith('~') or name == cls:
            continue
        if name.isupper() or name.startswith('Q_'):
            continue
        if not (s.endswith((';', '{')) or re.search(r'\)\s*(const|override|final|noexcept)', s)):
            continue
        if not signals:
            names.add(name)
    return names


def pure_names(body):
    """Names this class body declares pure virtual (`= 0`): every subclass must spell them out."""
    return {match.group(1) for match in PURE_DECL.finditer('\n'.join(body))}


def return_family(ret):
    """The class a return type hands back: the template argument of a smart pointer, else the type."""
    if not ret:
        return ''
    inner = re.search(r'<\s*([\w:]+)', ret)
    name = inner.group(1) if inner else ret
    return name.split('::')[-1].strip('*& ')


def is_qt(header):
    return header.startswith('Q') or header.startswith('Qt')


def audit(root, min_group, all_casts):
    files = list(walk(root))
    lines_by_file = {}
    for path in files:
        try:
            lines_by_file[path] = read(path)
        except OSError:
            continue

    enums = set()
    class_file = {}
    file_classes = {}
    derived_bases = {}
    derived = {}
    file_registries = {}
    members = {}
    pure = {}
    for path, lines in lines_by_file.items():
        if not path.endswith(('.h', '.hpp')):
            continue
        rel = os.path.relpath(path, root)
        for line in lines:
            enums.update(ENUM_DECL.findall(line))
        for name, bases, registries, body in class_blocks(lines):
            class_file.setdefault(name, rel)
            file_classes.setdefault(rel, set()).add(name)
            if bases:
                derived_bases.setdefault(name, bases)
                derived.setdefault(name, bases[0])
            if registries:
                file_registries.setdefault(rel, []).extend(registries)
            members[name] = method_names(body, name)
            pure[name] = pure_names(body)

    direct_children = {}
    for cls, bases in derived_bases.items():
        for base in bases:
            direct_children.setdefault(base, set()).add(cls)

    def descendants(base):
        seen = set()
        stack = list(direct_children.get(base, ()))
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(direct_children.get(cur, ()))
        return seen

    all_bases = {b for bs in derived_bases.values() for b in bs}
    family_descendants = {base: descendants(base) for base in all_bases}
    subclass_count = {base: len(desc) for base, desc in family_descendants.items()}

    managers = []
    singletons = []
    header_includes = {}
    text_by_enum = []
    downcasts = []
    targets = {}
    handlers = {}
    smells = []

    for path, lines in lines_by_file.items():
        rel = os.path.relpath(path, root)

        if path.endswith(('.h', '.hpp')):
            includes = [m.group(1) for m in (INCLUDE.match(l) for l in lines) if m]
            header_includes[rel] = includes
            for lineno, line in enumerate(lines, 1):
                singleton = STATIC_ACCESSOR.match(line)
                if singleton and singleton.group(1).split('::')[-1] in class_file:
                    singletons.append({'file': rel, 'line': lineno, 'type': singleton.group(1),
                                       'name': singleton.group(3), 'sigil': singleton.group(2)})
            by_family = {}
            for lineno, line in enumerate(lines, 1):
                match = ACCESSOR.match(line)
                if not match or match.group('name') in KEYWORDS:
                    continue
                if match.group('name') in class_file:
                    continue    # a constructor/destructor taking the key, not an accessor
                if match.group('name') in ('create', 'createAll', 'fill'):
                    continue    # the factory, not the entry callers ask by key
                ret = (match.group('ret') or '').strip()
                if ret in ('', 'void') and match.group('name').startswith('set'):
                    continue
                key = match.group('key').split('::')[-1]
                if key not in enums:
                    continue
                family = return_family(ret)
                kind = ('table' if subclass_count.get(family)
                        else 'keyed' if family in class_file else 'text')
                entry = {'name': match.group('name'), 'key': key, 'line': lineno,
                         'ret': ret, 'family': family, 'kind': kind}
                if kind == 'text':
                    text_by_enum.append(dict(entry, file=rel))
                else:
                    by_family.setdefault(family, []).append(entry)
                    if '*' in ret:
                        smells.append({'file': rel, 'line': lineno,
                                       'text': line.strip().rstrip(';'),
                                       'why': 'accessor returns a raw pointer'})

            manager_entry = None
            if by_family:
                family = max(by_family, key=lambda f: subclass_count.get(f, 0))
                accessors = by_family[family]
                manager_entry = (
                    family,
                    accessors[0]['kind'],
                    [{'name': a['name'], 'key': a['key'], 'line': a['line']} for a in accessors],
                )
            elif rel in file_registries:
                family, key = max(file_registries[rel], key=lambda fk: subclass_count.get(fk[0], 0))
                manager_entry = (family, 'table', [{'name': 'get', 'key': key, 'line': 0}])

            if manager_entry:
                family, kind, accessors = manager_entry
                imports = sorted({os.path.splitext(os.path.basename(h))[0]
                                  for h in includes} & family_descendants.get(family, set()))
                managers.append({
                    'file': rel,
                    'family': family,
                    'kind': kind,
                    'subclasses': subclass_count.get(family, 0),
                    'accessors': accessors,
                    'includes': len(includes),
                    'foreignIncludes': len([h for h in includes if not is_qt(h)]),
                    'headerImports': imports,
                })

        for lineno, line in enumerate(lines, 1):
            for kind, target in DOWNCast.findall(line):
                if kind == 'const_cast':
                    continue
                base = target.split('::')[-1]
                if not all_casts and base not in derived:
                    continue
                enum_token = re.search(r'\b(\w+::\w+)\s*\)', line)
                downcasts.append({
                    'file': rel, 'line': lineno, 'kind': kind, 'target': base,
                    'base': derived.get(base, ''),
                    'owner': class_file.get(base, ''),
                    'enumToken': enum_token.group(1) if enum_token else '',
                })
                slot = targets.setdefault(base, {'casts': 0, 'files': set()})
                slot['casts'] += 1
                slot['files'].add(rel)

            match = HANDLER.search(line)
            if match:
                handlers.setdefault((rel, match.group(1)), set()).add(match.group(3))

            if re.search(r'return\s+\*\s*(?:this\s*->\s*)?m_?\w+\s*\[', line):
                smells.append({'file': rel, 'line': lineno, 'text': line.strip(),
                               'why': 'slot handed out by reference'})

    groups = [{'file': file, 'cls': cls, 'count': len(words), 'words': sorted(words)}
              for (file, cls), words in handlers.items() if len(words) >= min_group]
    groups.sort(key=lambda g: (-g['count'], g['file']))

    by_base = {}
    for cls, base in derived.items():
        if cls in members and members[cls]:
            by_base.setdefault(base, []).append(cls)
    shared = []
    for base, siblings in by_base.items():
        if len(siblings) < 2:
            continue
        counts = {}
        for cls in siblings:
            for name in members[cls]:
                counts.setdefault(name, []).append(cls)
        repeated = {n: c for n, c in counts.items()
                    if len(c) >= 2
                    and n not in members.get(base, set())
                    and n not in pure.get(base, set())
                    and n not in FRAMEWORK_VIRTUALS}
        if repeated:
            shared.append({'base': base, 'siblings': len(siblings), 'repeated': repeated})
    shared.sort(key=lambda s: (-len(s['repeated']), s['base']))

    target_list = {name: {'casts': slot['casts'], 'files': sorted(slot['files'])}
                   for name, slot in targets.items()}
    leaked = sorted(({'target': name, 'casts': slot['casts'], 'files': slot['files']}
                     for name, slot in target_list.items() if len(slot['files']) >= 2),
                    key=lambda d: (-len(d['files']), -d['casts'], d['target']))

    managers.sort(key=lambda m: (m['kind'] != 'table', -m['subclasses'], m['file']))
    manager_files = {m['file'] for m in managers if m['kind'] == 'table'}
    manager_classes = set()
    for mf in manager_files:
        manager_classes.update(file_classes.get(mf, set()))
    for item in singletons:
        ret_type = item['type'].split('::')[-1]
        item['manager'] = ret_type in manager_classes
    singletons.sort(key=lambda s: (not s['manager'], s['file'], s['line']))
    text_by_enum.sort(key=lambda t: (t['file'], t['line']))
    downcasts.sort(key=lambda d: (d['target'], d['file'], d['line']))
    return {
        'root': root,
        'derivedCount': len(derived),
        'managers': managers,
        'singletons': singletons,
        'textByEnum': text_by_enum,
        'downcasts': downcasts,
        'targets': dict(sorted(target_list.items(),
                               key=lambda kv: (-len(kv[1]['files']), -kv[1]['casts'], kv[0]))),
        'leakedTargets': leaked,
        'handlerGroups': groups,
        'sharedMembers': shared,
        'ownershipSmells': smells,
    }


def report(data):
    out = []
    out.append('== 1. manager candidates: an accessor keyed by an enum declared in the tree (1) ==')
    candidates = [m for m in data['managers'] if m['kind'] == 'table']
    if not candidates:
        out.append('   (none)')
    for m in data['managers']:
        accessors = ', '.join('%s(%s)' % (a['name'], a['key']) for a in m['accessors'])
        out.append('   %-56s includes=%-3d [%s] %s'
                   % (m['file'], m['includes'], m['kind'], accessors))
        if m['kind'] == 'table':
            out.append('      family=%-18s subclasses=%-3d headerImports=%d'
                       % (m['family'], m['subclasses'], len(m['headerImports'])))
            if m['headerImports']:
                out.append('      !! header pulls in its own subclasses: %s'
                           % ', '.join(m['headerImports']))
    if data['singletons']:
        mine = [s for s in data['singletons'] if s['manager']]
        other = len(data['singletons']) - len(mine)
        if mine:
            out.append('')
            out.append('   singleton accessors of a manager (step 3 - a class beside it, not a method):')
            for s in mine:
                out.append('   %-46s static %s%s %s()'
                           % ('%s:%d' % (s['file'], s['line']), s['type'], s['sigil'], s['name']))
        if other:
            out.append('   (%d other singleton accessors not tied to a manager, see --json)' % other)
    if data['textByEnum']:
        out.append('')
        out.append('   text by enum (skip - a table or array; a base buys nothing here):')
        for t in data['textByEnum'][:12]:
            out.append('   %-56s %s(%s)' % (t['file'], t['name'], t['key']))
        if len(data['textByEnum']) > 12:
            out.append('   ... %d more, see --json' % (len(data['textByEnum']) - 12))
    out.append('')
    out.append('   read: headerImports should be 0 - enum + base in the header, subclasses only in')
    out.append('         the .cpp. A candidate whose accessors are text builders is not a manager.')
    out.append('         A singleton is earned only for a process-wide manager; one that holds a')
    out.append('         session or per-request state stays per-session, and a stateless shared twin is')
    out.append('         named for its purpose (previewXxx()), never getSingleXxx().')

    out.append('')
    out.append('== 2. downcast sites: caller casts the common base back to a subclass (2) ==')
    if not data['downcasts']:
        out.append('   (none)')
    static = [d for d in data['downcasts'] if d['kind'].startswith('static')]
    checked = [d for d in data['downcasts'] if d['kind'].startswith('dynamic')]
    reinterpret = [d for d in data['downcasts'] if d['kind'].startswith('reinterpret')]
    out.append('   %d total (static_* %d / dynamic_* %d / reinterpret_* %d; const_cast excluded)'
               % (len(data['downcasts']), len(static), len(checked), len(reinterpret)))
    spread = ', '.join('%s=%d/%d' % (name, slot['casts'], len(slot['files']))
                       for name, slot in data['targets'].items())
    out.append('   by target (casts/files): ' + (spread or '(none)'))
    if data['leakedTargets']:
        out.append('   same target cast in >=2 files (%d of %d targets):'
                   % (len(data['leakedTargets']), len(data['targets'])))
        for item in data['leakedTargets'][:10]:
            out.append('      %-24s %d casts / %d files: %s'
                       % (item['target'], item['casts'], len(item['files']),
                          ', '.join(item['files'][:5])))
        if len(data['leakedTargets']) > 10:
            out.append('      ... %d more, see --json' % (len(data['leakedTargets']) - 10))
    for d in data['downcasts'][:40]:
        out.append('   %-58s %-24s base=%-14s %s %s'
                   % ('%s:%d' % (d['file'], d['line']), d['target'], d['base'] or '?',
                      d['kind'], d['enumToken']))
    if len(data['downcasts']) > 40:
        out.append('   ... %d more, see --json' % (len(data['downcasts']) - 40))
    out.append('')
    out.append('   read: one target cast in one file is form A/B and fine. The same target in')
    out.append('         two or more files means the cast leaked out: keep it inside the member\'s own')
    out.append('         accessor, return the concrete type, or push it onto the base.')

    out.append('')
    out.append('== 3. repeated per-item handler groups (3) ==')
    if not data['handlerGroups']:
        out.append('   (none)')
    for g in data['handlerGroups']:
        out.append('   %-46s %d: %s' % (g['file'], g['count'], ', '.join(g['words'])))
    out.append('')
    out.append('   read: the same suffix (Added/Removed/Renamed) N times -> collapse into one')
    out.append('         enum-keyed entry')

    out.append('')
    out.append('== 4. same-name members across siblings, overrides dropped (5) ==')
    if not data['sharedMembers']:
        out.append('   (none)')
    for item in data['sharedMembers'][:10]:
        out.append('   base=%-18s siblings=%-3d repeated names=%d'
                   % (item['base'], item['siblings'], len(item['repeated'])))
        top = sorted(item['repeated'].items(), key=lambda kv: (-len(kv[1]), kv[0]))[:6]
        for name, owners in top:
            out.append('      %-28s in %d/%d: %s'
                       % (name, len(owners), item['siblings'], ', '.join(owners[:6])))
    out.append('')
    out.append('   read: same kind + high repetition is what justifies extracting common')
    out.append('         functionality. Pure virtual overrides and framework virtuals are already')
    out.append('         shared by construction and are dropped here; names alone are still a hint -')
    out.append('         confirm the bodies repeat. Low counts: do not extract.')
    out.append('         A key accessor every sibling repeats belongs on the base, not in')
    out.append('         each member: XxxBase(XxxKind) + non-virtual kind().')

    out.append('')
    out.append('== 5. ownership smells in keyed accessors (7) ==')
    if not data['ownershipSmells']:
        out.append('   (none)')
    for item in data['ownershipSmells'][:20]:
        out.append('   %-46s %-46s %s' % ('%s:%d' % (item['file'], item['line']),
                                          item['text'][:46], item['why']))
    out.append('')
    out.append('   read: a table of smart pointers hands out smart pointers. Raw stays only for')
    out.append('         ownership decided elsewhere - a back-pointer to the owner, or an object a')
    out.append('         framework parent deletes - and the reason is written at that line.')
    return '\n'.join(out)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', default='.', help='source root (default: current directory)')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--min-group', type=int, default=3)
    parser.add_argument('--all-casts', action='store_true',
                        help='also list casts to scalars and framework types')
    args = parser.parse_args()

    if not os.path.isdir(args.root):
        print('root not found: %s' % args.root, file=sys.stderr)
        return 2

    data = audit(args.root, args.min_group, args.all_casts)
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print(report(data))
    return 0


if __name__ == '__main__':
    sys.exit(main())
