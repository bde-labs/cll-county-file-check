from __future__ import annotations

import collections
import csv
import io
import re
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

HEADERS = ('fips state code', 'fips county code', 'county name', 'state', 'cbsa number', 'one unit limit', 'two unit limit', 'three unit limit', 'four unit limit')
UNITS = ('one', 'two', 'three', 'four')
STATUTORY = {2, 15, 66, 78}

# The input format places no digit limit on money or command-line overrides.
# Python 3.11 and later otherwise limit decimal integer parsing and formatting.
if hasattr(sys, 'set_int_max_str_digits'):
    sys.set_int_max_str_digits(0)

class InputError(Exception):
    pass

@dataclass
class Row:
    number: int
    state_fips: Optional[int]
    county_fips: Optional[int]
    name: str
    state: str
    cbsa: Optional[str]
    limits: Optional[Tuple[int, int, int, int]]

    def key(self) -> Optional[Tuple[int, int]]:
        if self.state_fips is None or self.county_fips is None:
            return None
        return (self.state_fips, self.county_fips)

    def label(self) -> str:
        return '%02d-%03d (%s, %s)' % (self.state_fips, self.county_fips, self.name, self.state)

@dataclass
class FileResult:
    path: str
    layout: str
    rows: List[Row]
    count: int
    baseline: Optional[int]
    ceiling: Optional[int]
    findings: List[dict]

    def metadata(self) -> dict:
        return dict(path=self.path, layout=self.layout, rows=self.count, baseline=self.baseline, ceiling=self.ceiling)

def finding(file: str, row: int, check: str, severity: str, message: str) -> dict:
    return dict(file=file, row=row, check_id=check, severity=severity, message=message)

def money(value: str) -> Tuple[Optional[int], Optional[str]]:
    if re.fullmatch(r'[0-9]+', value):
        style = 'plain-integer'
        digits = value
    elif re.fullmatch(r' *\$[0-9]{1,3}(?:,[0-9]{3})* *| *\$[0-9]+ *', value):
        style = 'text-money'
        digits = value.replace('$', '').replace(',', '').replace(' ', '')
    else:
        return None, None
    number = int(digits)
    return (number, style) if number > 0 else (None, None)

def mode(values: list):
    counts = collections.Counter(values)
    return min(counts, key=lambda item: (-counts[item], item)) if counts else None

def parse(path: str, raw: bytes, baseline_override: Optional[int] = None, ceiling_override: Optional[int] = None) -> FileResult:
    if b'\x00' in raw:
        raise InputError('%s: NUL byte in input' % path)
    bom = raw.startswith(b'\xef\xbb\xbf')
    try:
        text = (raw[3:] if bom else raw).decode('utf-8')
    except UnicodeDecodeError:
        raise InputError('%s: invalid UTF-8' % path)
    if not text.strip():
        raise InputError('%s: empty file' % path)
    # A valid money field can be longer than the CSV module's default limit.
    if len(text) > csv.field_size_limit():
        csv.field_size_limit(len(text))
    try:
        records = list(csv.reader(io.StringIO(text, newline=''), strict=True))
    except csv.Error as exc:
        raise InputError('%s: malformed CSV: %s' % (path, exc))
    if not records:
        raise InputError('%s: empty file' % path)
    header = records[0]
    normalized = [re.sub(r'[ \t\r\n_-]+', ' ', cell.lower()).strip() for cell in header]
    missing = [h for h in HEADERS if h not in normalized]
    if missing:
        raise InputError('%s: missing required columns: %s' % (path, ', '.join(missing)))
    indexes = [normalized.index(h) for h in HEADERS]
    findings: List[dict] = []
    def add(row: int, check: str, severity: str, message: str) -> None:
        findings.append(finding(path, row, check, severity, message))
    for h in HEADERS:
        if normalized.count(h) > 1:
            add(1, 'layout', 'error', 'duplicate required column: ' + h)
    for h in normalized:
        if h not in HEADERS:
            add(1, 'layout', 'error', 'unrecognised column: ' + h)
    headers = [header[i] for i in indexes]
    has_under = any('_' in h for h in headers)
    has_space = any(any(c in h for c in ' -\n') for h in headers)
    header_style = 'underscore' if has_under and not has_space else 'spaced' if has_space and not has_under else 'mixed'
    styles = set()
    rows: List[Row] = []
    seen: Dict[Tuple[int, int], int] = {}
    if len(records) == 1:
        add(0, 'layout', 'error', 'header-only file has 0 data rows')
    for number, rawrow in enumerate(records[1:], 2):
        if len(rawrow) != len(header):
            add(number, 'layout', 'error', 'expected %d fields, found %d' % (len(header), len(rawrow)))
            continue
        cells = [rawrow[i] for i in indexes]
        for h, cell in zip(HEADERS, cells):
            if not cell.strip():
                add(number, 'layout', 'error', 'blank required cell: ' + h)
        def fips(cell: str, pattern: str, label: str) -> Optional[int]:
            if re.fullmatch(pattern, cell):
                return int(cell)
            if cell.strip():
                add(number, 'layout', 'error', 'invalid %s: %s' % (label, cell))
            return None
        sf = fips(cells[0], r'[0-9]{1,2}', HEADERS[0])
        cf = fips(cells[1], r'[0-9]{1,3}', HEADERS[1])
        cbsa = cells[4] if re.fullmatch(r'[0-9]{5}', cells[4]) else None
        if cbsa is None and cells[4].strip():
            add(number, 'layout', 'error', 'invalid cbsa number: ' + cells[4])
        limits = []
        for h, cell in zip(HEADERS[5:], cells[5:]):
            val, style = money(cell)
            if style:
                styles.add(style)
            if val is None and cell.strip():
                add(number, 'layout', 'error', 'invalid %s: %s' % (h, cell))
            limits.append(val)
        parsed = tuple(limits) if all(v is not None for v in limits) else None
        row = Row(number, sf, cf, cells[2], cells[3], cbsa, parsed)
        rows.append(row)
        key = row.key()
        if key is not None:
            if key in seen:
                add(number, 'layout', 'error', 'duplicate county key %02d-%03d (first seen at row %d)' % (*key, seen[key]))
            else:
                seen[key] = number
    layout = 'bom-underscore-integer' if bom and header_style == 'underscore' and styles == {'plain-integer'} else 'spaced-text-money' if not bom and header_style == 'spaced' and styles == {'text-money'} else 'mixed'
    # File-level layout information precedes row checks in the report.
    findings.insert(0, finding(path, 0, 'layout', 'info', 'detected layout %s (%d data rows)' % (layout, len(records)-1)))
    if len(styles) > 1:
        findings.insert(1, finding(path, 0, 'layout', 'warning', 'file mixes both plain-integer and text-money styles'))
    valid = [r for r in rows if r.limits is not None]
    baseline = baseline_override if baseline_override is not None else mode([r.limits[0] for r in valid])
    ceiling = ceiling_override if ceiling_override is not None else ((3 * baseline + 25) // 50) * 25 if baseline is not None else None
    multi = mode([r.limits[1:] for r in valid if r.limits[0] == baseline])
    if baseline is not None:
        for r in valid:
            u = r.limits
            def rule(message: str) -> None:
                add(r.number, 'rules', 'error', message)
            if any(v % 25 for v in u): rule('limits must be multiples of 25')
            if any(u[i] > u[i+1] for i in range(3)): rule('limits must be monotone non-decreasing')
            if u[0] < baseline: rule('one-unit limit is below baseline')
            if u[0] == baseline:
                for i in range(1, 4):
                    if u[i] % 50: rule('%s-unit baseline limit must be a multiple of 50' % UNITS[i])
                if multi is not None and u[1:] != multi: rule('baseline multi-unit limits differ from the most common baseline row')
            if r.state_fips is not None:
                if r.state_fips in STATUTORY:
                    if 2*u[0] < 3*baseline or 4*u[0] > 9*baseline: rule('statutory area one-unit limit is outside 150% to 225% of baseline')
                    if multi is not None:
                        for i in range(1, 4):
                            # Statutory-area multi-unit limits lie between 150% and 225% of the
                            # baseline multi-unit limit. FHFA rounds high-cost limits down to
                            # the nearest $25, so the 225% ceiling is floored, never rounded up.
                            low, high = (3*multi[i-1] // 50) * 25, (9*multi[i-1] // 100) * 25
                            if not low <= u[i] <= high: rule('statutory area %s-unit limit is outside 150%% to 225%% of baseline' % UNITS[i])
                else:
                    if u[0] > ceiling: rule('one-unit limit exceeds ceiling')
                    if multi is not None:
                        for i in range(1, 4):
                            if 2*u[i] > 3*multi[i-1]: rule('%s-unit limit exceeds 150%% of baseline' % UNITS[i])
            if u[0] == ceiling and multi is not None:
                for i in range(1, 4):
                    if 2*u[i] != 3*multi[i-1]: add(r.number, 'ceiling-row', 'error', '%s-unit ceiling limit is not 150%% of baseline' % UNITS[i])
            intermediate = (2*u[0] > 3*baseline and 4*u[0] < 9*baseline and u[0] != ceiling) if r.state_fips in STATUTORY else baseline < u[0] < ceiling
            if intermediate:
                for i, mult in enumerate((128021583, 154748201, 192314149), 1):
                    if abs(u[i]*100000000-u[0]*mult) > 5000000000:
                        add(r.number, 'ceiling-row', 'warning', '%s-unit limit differs from the HERA multiplier by more than $50; FHFA computes high-cost multi-unit limits from local medians not present in the file' % UNITS[i])
        groups: Dict[str, List[Row]] = {}
        for r in valid:
            if r.cbsa and r.cbsa != '99999' and r.key() is not None:
                groups.setdefault(r.cbsa, []).append(r)
        for cbsa, group in sorted(groups.items()):
            if len({r.limits for r in group}) > 1:
                detail = '; '.join('%s=%s' % (r.label(), '/'.join('$%s' % format(v, ',') for v in r.limits)) for r in group)
                add(group[0].number, 'cbsa', 'warning', 'CBSA %s has split limits (%s); FHFA FAQ question 14 states all counties in a CBSA receive the highest county\'s limit, and the reason for a split is not published in this file' % (cbsa, detail))
    return FileResult(path, layout, rows, len(records)-1, baseline, ceiling, findings)

def compare(old: FileResult, new: FileResult) -> Tuple[dict, List[dict]]:
    def mapping(result: FileResult) -> dict:
        result_map = {}
        for row in result.rows:
            if row.key() is not None:
                result_map.setdefault(row.key(), row)
        return result_map
    a, b = mapping(old), mapping(new)
    old_only, new_only = sorted(a.keys()-b.keys()), sorted(b.keys()-a.keys())
    show = lambda keys: ['%02d-%03d' % key for key in keys]
    counts = dict(matched=0, rose=0, unchanged=0, fell=0)
    findings = []
    for key in sorted(a.keys() & b.keys()):
        x, y = a[key], b[key]
        if x.limits is None or y.limits is None: continue
        counts['matched'] += 1
        counts['rose' if y.limits[0] > x.limits[0] else 'fell' if y.limits[0] < x.limits[0] else 'unchanged'] += 1
        for i in range(4):
            if y.limits[i] < x.limits[i]:
                findings.append(finding(new.path, y.number, 'pair', 'error', '%s: %s-unit limit fell from $%s to $%s (violates FHFA hold-harmless rule)' % (y.label(), UNITS[i], format(x.limits[i], ','), format(y.limits[i], ','))))
    path = old.path + '..' + new.path
    findings.append(finding(path, 0, 'pair', 'info', 'one-unit limit changes across %(matched)d matched counties: %(rose)d rose, %(unchanged)d unchanged, %(fell)d fell' % counts))
    if old_only or new_only:
        message = 'county key set differs: %d only in old [%s], %d only in new [%s]' % (len(old_only), ', '.join(show(old_only)), len(new_only), ', '.join(show(new_only)))
        if all(key[0] == 9 for key in old_only + new_only): message += ' (all differences are in state 09: Connecticut county-to-planning-region replacement in 2026)'
        findings.append(finding(path, 0, 'pair', 'warning', message))
    return dict(old_file=old.path, new_file=new.path, **counts, only_in_old=show(old_only), only_in_new=show(new_only)), findings
