from __future__ import annotations

import argparse
import json
import re
import sys
from typing import List, Optional
from . import InputError, compare, parse


def positive(value: str) -> int:
    if not re.fullmatch(r'[1-9][0-9]*', value):
        raise argparse.ArgumentTypeError('must be a positive ASCII integer')
    return int(value)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description='Check county limit CSV files offline', allow_abbrev=False)
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--pair', action='store_true')
    parser.add_argument('--baseline', type=positive)
    parser.add_argument('--ceiling', type=positive)
    parser.add_argument('files', nargs='+')
    args = parser.parse_args(argv)
    if args.pair and (len(args.files) != 2 or args.baseline is not None or args.ceiling is not None):
        parser.error('--pair requires exactly two files and no overrides')
    results = []
    try:
        for path in args.files:
            try:
                with open(path, 'rb') as source:
                    raw = source.read()
            except OSError as exc:
                raise InputError('%s: %s' % (path, exc.strerror))
            results.append(parse(path, raw, args.baseline, args.ceiling))
    except InputError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    findings = [f for result in results for f in result.findings]
    pair = None
    if args.pair:
        pair, pair_findings = compare(results[0], results[1])
        findings.extend(pair_findings)
    summary = dict(files=len(results), errors=sum(f['severity'] == 'error' for f in findings), warnings=sum(f['severity'] == 'warning' for f in findings), infos=sum(f['severity'] == 'info' for f in findings))
    status = 'fail' if summary['errors'] else 'pass'
    if args.json:
        output = dict(mode='pair' if args.pair else 'single', status=status, files=[r.metadata() for r in results], findings=findings, summary=summary)
        if pair is not None: output['pair'] = pair
        print(json.dumps(output, indent=2))
    else:
        for f in findings:
            print('{file}:{row} {check_id} {severity}: {message}'.format(**f))
        print('summary: files={files} errors={errors} warnings={warnings} infos={infos} status='.format(**summary) + status)
    return 1 if summary['errors'] else 0

if __name__ == '__main__':
    sys.exit(main())
