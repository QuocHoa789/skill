"""Produce a non-executable, line-addressable Luau source listing and a rename map."""
import argparse
import bisect
import hashlib
import json
from pathlib import Path
import re
import subprocess


def parse(source):
    script = Path(__file__).with_name('parse-luau.mjs')
    result = subprocess.run(['node', '--max-old-space-size=384', script],
                            input=source.encode(), stdout=subprocess.PIPE,
                            timeout=30, check=True)
    return json.loads(result.stdout)


def unwrap(n):
    while n[0] == 'parenthesized_expression':
        n = n[3][1]
    return n


precedence = {'or': 1, 'and': 2, '==': 3, '~=': 3, '<=': 3, '>=': 3,
              '<': 3, '>': 3, '..': 4, '+': 5, '-': 5, '*': 6, '/': 6,
              '//': 6, '%': 6, '^': 8}


def redundant(n, parent):
    p = parent[0]
    if p == 'parenthesized_expression':
        return True  # The outer pair is tested against the innermost value.
    inner = unwrap(n)
    kind = inner[0]
    if kind in ('identifier', 'dot_index_expression', 'bracket_index_expression'):
        return True
    if kind == 'function_call':
        # Parentheses can force one return value. Keep them in list positions.
        return p in ('binary_expression', 'unary_expression', 'if_statement',
                     'elseif_statement', 'repeat_statement', 'while_statement',
                     'function_call', 'dot_index_expression', 'method_index_expression',
                     'bracket_index_expression')
    if p in ('function_call', 'dot_index_expression', 'method_index_expression',
             'bracket_index_expression'):
        return False
    if kind in ('true', 'false', 'nil', 'number', 'string'):
        return True
    if kind not in ('binary_expression', 'unary_expression'):
        return False
    if p not in ('binary_expression', 'unary_expression'):
        return True
    priority = 7 if kind == 'unary_expression' else precedence[inner[3][1][0]]
    if p == 'unary_expression':
        return priority > 7 or (priority == 7 and parent[3][0][0] == 'not')
    op = parent[3][1][0]
    if priority != precedence[op]:
        return priority > precedence[op]
    return (parent[3][0] is n) != (op in ('^', '..'))


def label(value):
    words = re.findall(r'[a-zA-Z][a-zA-Z0-9]*', value)
    if not words:
        return ''
    first = words[0]
    start = re.match(r'[A-Z]+(?=[A-Z][a-z]|$)', first)
    cut = len(start[0]) if start else 1
    return first[:cut].lower() + first[cut:] + ''.join(w[0].upper() + w[1:] for w in words[1:4])


def role(expr, index=0):
    if index and not re.match(r'(?:x?pcall|loadstring)\(', expr):
        return ''
    if re.match(r'x?pcall\(', expr):
        return {0: 'callOk', 1: 'callResult'}.get(index, '')
    if expr.startswith('loadstring('):
        return {0: 'compiledChunk', 1: 'compileError'}.get(index, '')
    m = re.fullmatch(r'state\[stateSlots\.(\w+)\](\(.*\))?', expr, re.S)
    if m:
        if not m[2]:
            return m[1] + 'Ref'
        if m[1].startswith('get'):
            return label(m[1][3:])
        return {'newVector3': 'vector', 'newCFrame': 'transform', 'peekSave': 'saveData',
                'readFieldEggs': 'fieldEggs', 'resolvePlot': 'plot'}.get(m[1], '')
    if m := re.match(r'registerJob\(\{\s*name\s*=\s*"([\w -]+)"', expr):
        return label(m[1]) + 'Job'
    if m := re.fullmatch(r'(?:[\w.]+[.:])?(GetService|getService|Instance\.new|createInstance|FindFirstChild|WaitForChild|FindFirstChildOfClass|FindFirstChildWhichIsA|GetAttribute|Section|Dropdown|Slider|Button|Input)\("([\w /-]{1,52})"(?:,.*)?\)', expr, re.S):
        suffix = {'Section':'Section', 'Dropdown':'Dropdown', 'Slider':'Slider',
                  'Button':'Button', 'Input':'Input', 'GetAttribute':'Attribute'}.get(m[1], '')
        return label(m[2].split('/')[-1]) + suffix
    if m := re.fullmatch(r'[\w.]+\.(\w{4,})', expr):
        return label(m[1]) + 'Ref'
    if m := re.fullmatch(r'[\w.]+:(GetChildren|GetPlayers|GetDescendants|GetPivot|GetServerTimeNow|Clone)\(\)', expr):
        return label(m[1].removeprefix('Get'))
    if m := re.fullmatch(r'(?:\w+\.)?(Vector3|Vector2|CFrame|UDim2|UDim|Color3)\.\w+\(.*\)', expr, re.S):
        return {'Color3':'color', 'CFrame':'transform'}.get(m[1], label(m[1]) + 'Value')
    if re.fullmatch(r'type\(\w+\) == "\w+"', expr):
        return 'is' + expr.split('"')[1].capitalize()
    if expr.startswith('table.pack('):
        return 'packedResults'
    if re.fullmatch(r'typeof\(\w+\)', expr):
        return 'valueType'
    return {'os.clock()':'clockTime', 'os.time()':'timestamp', 'tick()':'timestamp',
            'math.huge':'infinity', 'ipairs':'iterateArray', 'pairs':'iterateTable',
            'next':'nextEntry', 'tostring':'asString', 'tonumber':'asNumber'}.get(expr, '')


# Parameter positions verified from the setting helpers in the Venyx factory.
SETTING_PARAMS = {
    'createSettingToggle': ['uiSection', 'caption', 'settingKey', 'defaultEnabled', 'onToggle', 'toggleOption'],
    'createSettingDropdown': ['uiSection', 'caption', 'settingKey', 'choices', 'defaultChoice', 'onSelect', 'allowCustom', 'dropdownOption'],
    'createSettingSlider': ['uiSection', 'caption', 'settingKey', 'lowerBound', 'upperBound', 'defaultValue', 'sliderOptionA', 'sliderOptionB', 'onSlide'],
}


class Analysis:
    def __init__(self, source, tree):
        self.source = source
        self.bindings = []
        self.refs = {}
        self.parens = []
        self.identifiers = set()
        self.setting_helpers = all('local function ' + key + '(' in source for key in SETTING_PARAMS)
        self.visit(tree, {}, tree[2])
        self.structure = hashlib.sha256()
        self.fingerprint(tree)

    def text(self, n):
        return self.source[n[1]:n[2]]

    def bind(self, n, env, end, guess='', parameter=False):
        name = self.text(n)
        env[name] = len(self.bindings)
        self.refs[n[1]] = len(self.bindings)
        self.bindings.append(dict(old=name, start=n[1], end=end, uses=[n[1]],
                                  roles=[guess] if guess else [], exported=set(), parameter=parameter))

    def visit(self, n, env, end, parent=None):
        kind, start, stop, ch = n
        if kind == 'identifier':
            name = self.text(n)
            if name in env:
                self.refs[start] = env[name]
                self.bindings[env[name]]['uses'].append(start)
            return
        if not ch:
            return
        if kind == 'parenthesized_expression' and redundant(n, parent):
            self.parens.append((start, stop - 1))
        if kind == 'block':
            env, end = env.copy(), stop
        if kind == 'repeat_statement':
            # The until condition can see variables declared in the repeat body.
            scope = env.copy()
            for c in ch:
                if c[0] == 'block':
                    for statement in c[3]:
                        self.visit(statement, scope, stop, c)
                else:
                    self.visit(c, scope, stop, n)
            return
        if kind in ('dot_index_expression', 'method_index_expression'):
            self.visit(ch[0], env, end, n)
            return
        if kind == 'field' and len(ch) == 3 and ch[0][0] == 'identifier':
            self.visit(ch[-1], env, end, n)
            return
        if kind in ('function_definition', 'function_declaration'):
            local = ch[0][0] == 'local'
            hints = []
            if kind == 'function_declaration':
                name = ch[2 if local else 1]
                if self.setting_helpers:
                    hints = SETTING_PARAMS.get(self.text(name), [])
                if local:
                    self.bind(name, env, end)
                else:
                    self.visit(name, env, end, n)
            elif self.setting_helpers and parent[0] == 'arguments':
                prefix = self.source[max(0, parent[1]-20):parent[1]]
                if prefix.endswith('createSettingToggle') and ch and parent[3].index(n) == 9:
                    hints = ['toggleEnabled']
            scope = env.copy()
            if kind == 'function_declaration' and name[0] == 'method_index_expression':
                scope.pop('self', None)
            for c in ch:
                if c[0] == 'parameters':
                    params = [p for p in c[3] if p[0] == 'parameter']
                    for i, param in enumerate(params):
                        if param[3][0][0] == 'identifier':
                            guess = hints[i] if len(hints) == len(params) else ''
                            self.bind(param[3][0], scope, stop, guess, parameter=True)
                if c[0] == 'block':
                    self.visit(c, scope, stop, n)
            return
        if kind == 'for_statement':
            clause, scope = ch[1], env.copy()
            parts = clause[3]
            if clause[0] == 'for_generic_clause':
                self.visit(parts[-1], env, end, clause)
                names = parts[0][3][::2]
                iterator = self.text(parts[-1])
                hints = []
                if iterator.startswith('ipairs('):
                    hints = ['arrayIndex', 'item']
                    if collection := re.fullmatch(r'ipairs\((?:\w+\.)*(\w+)(?: or \{\})?\)', iterator):
                        hints[1] = {'jobs':'jobItem', 'eggs':'eggItem', 'connections':'connectionItem',
                                    'pathComponents':'pathComponent', 'tabDefinitions':'tabDefinition',
                                    'raritiesAscending':'rarityName', 'raritiesDescending':'rarityName',
                                    'keypoints':'keypoint', 'gearNames':'gearName'}.get(collection[1], 'item')
                    for suffix, hint in [('GetChildren())', 'child'), ('GetPlayers())', 'player'),
                                         ('GetDescendants())', 'descendant')]:
                        if iterator.endswith(suffix):
                            hints[1] = hint
                elif iterator.startswith(('pairs(', 'next,')):
                    hints = ['entryKey', 'entryValue']
                for i, name in enumerate(names):
                    self.bind(name, scope, stop, hints[i] if i < len(hints) else '')
            else:
                for c in parts[1:]:
                    self.visit(c, env, end, clause)
                self.bind(parts[0], scope, stop, 'loopIndex')
            for c in ch[2:]:
                self.visit(c, scope, stop, n)
            return
        if kind in ('variable_declaration', 'assignment_statement', 'update_statement'):
            local = kind == 'variable_declaration'
            assignment = ch[1] if local else n
            if assignment[0] == 'variable_list':
                for name in assignment[3][::2]:
                    self.bind(name, env, end)
                return
            lhs, _, rhs = assignment[3]
            values = rhs[3][::2]
            self.visit(rhs, env, end, assignment)
            for i, name in enumerate(lhs[3][::2]):
                value = values[min(i, len(values)-1)]
                offset = max(0, i-len(values)+1)
                hint = role(self.text(unwrap(value)), offset)
                if local:
                    self.bind(name, env, end, hint)
                else:
                    self.visit(name, env, end, lhs)
                    if name[0] == 'identifier' and name[1] in self.refs:
                        self.bindings[self.refs[name[1]]]['roles'].append(hint)
                    if name[0] == 'dot_index_expression' and value[0] == 'identifier' and not offset and value[1] in self.refs:
                        b = self.bindings[self.refs[value[1]]]
                        prop = self.text(name[3][-1])
                        if len(prop) >= 4 and prop[0].islower():
                            b['exported'].add(prop)
            return
        for c in ch:
            self.visit(c, env, end, n)

    def fingerprint(self, n):
        kind, start, _, ch = n
        if kind == 'parenthesized_expression':
            self.fingerprint(ch[1])
            return
        self.structure.update(kind.encode() + b'(')
        if not ch:
            value = self.text(n)
            if kind == 'identifier':
                self.identifiers.add(value)
                if start in self.refs:
                    value = '@' + str(self.refs[start])
            self.structure.update(value.encode() + b'\0')
        for c in ch:
            self.fingerprint(c)
        self.structure.update(b')')

    def rewrite(self):
        replacements, names, rename_map = {}, {}, []
        line_ends = [m.start() for m in re.finditer('\n', self.source)]
        for left, right in self.parens:
            replacements[left] = (left+1, '')
            replacements[right] = (right+1, '')
        for b in self.bindings:
            if not re.fullmatch(r'[A-Za-z_]\w?', b['old']) or (b['old'] == '_' and len(b['uses']) == 1):
                continue
            guesses = set(b['roles'])
            if not guesses and not b['parameter'] and len(b['exported']) == 1:
                guesses = b['exported']
            if len(guesses) != 1:
                continue
            base = next(iter(guesses))
            if not re.fullmatch('[a-z][a-zA-Z0-9_]{2,44}', base):
                continue
            if len(b['uses']) == 1 and base in ('arrayIndex','entryKey'):
                base = 'unused' + base[0].upper() + base[1:]
            new, suffix = base, 1
            while new in self.identifiers or names.get(new, -1) > b['start'] or new in KEYWORDS:
                suffix += 1
                new = f'{base}_{suffix}'
            names[new] = b['end']
            for pos in b['uses']:
                replacements[pos] = (pos + len(b['old']), new)
            rename_map.append({'line': 1+bisect.bisect_left(line_ends, b['start']),
                               'from':b['old'], 'to':new, 'occurrences':len(b['uses'])})
        out, cursor = [], 0
        for pos, (stop, text) in sorted(replacements.items()):
            assert cursor <= pos
            out.extend((self.source[cursor:pos], text))
            cursor = stop
        out.append(self.source[cursor:])
        return ''.join(out), rename_map


KEYWORDS = set('and break do else elseif end false for function if in local nil not or repeat return then true until while continue type export'.split())


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input', type=Path, help='UTF-8 Luau with credentials already masked')
    ap.add_argument('prefix', type=Path, help='New listing and map basename')
    args = ap.parse_args()
    if args.input.stat().st_size > 3_000_000:
        ap.error('Input exceeds 3 MB')
    source = args.input.read_text(encoding='utf-8')
    if re.search(r'\b(?:secret|token|api_?key|password)\s*=\s*[\"\x27](?!\[REDACTED)[^\"\x27]{8,}', source, re.I):
        ap.error('Mask literal credentials first')
    first = Analysis(source, parse(source))
    output, renames = first.rewrite()
    digest = first.structure.hexdigest()
    stats = {'lines':len(source.splitlines()), 'renamed':len(renames),
             'occurrences':sum(r['occurrences'] for r in renames), 'parentheses':len(first.parens)}
    del first
    second = Analysis(output, parse(output))
    if digest != second.structure.hexdigest() or source.count('\n') != output.count('\n'):
        raise ValueError('Unexpected structural or binding change; refusing output')
    listing = Path(str(args.prefix)+'.txt')
    mapping = Path(str(args.prefix)+'.json')
    if listing.exists() or mapping.exists():
        ap.error('Output already exists')
    lines = source.split('\n')
    sections = [{'line':i, 'name':match[1]} for i, line in enumerate(lines, 1)
                if (match := re.match(r'\s*loadSection\("([a-zA-Z0-9_#-]+)"', line))]
    missing = [{'line':i, 'description':match[1]} for i, line in enumerate(lines, 1)
               if (match := re.match(r'\s*-- Unresolved protected callback: (.+)', line))]
    data = {'source_sha256':hashlib.sha256(source.encode()).hexdigest(),
            'normalized_ast_sha256':digest, 'stats':stats, 'sections':sections,
            'unresolved_callbacks':missing, 'renames':renames}
    with listing.open('x',encoding='utf-8') as out:
        for number, line in enumerate(output.split('\n'), 1):
            if number <= stats['lines']:
                out.write(f'{number:05d} | {line}\n')
    with mapping.open('x',encoding='utf-8') as out:
        json.dump(data, out, indent=2)
    print(json.dumps(stats))


if __name__ == '__main__':
    main()
