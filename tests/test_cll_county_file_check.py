from __future__ import annotations

import contextlib
import csv
import io
import json
import unittest
from pathlib import Path
from typing import List
from unittest.mock import patch

from cll_county_file_check import InputError, compare, parse
from cll_county_file_check.__main__ import main

HEADER = ['FIPS State Code', 'FIPS County Code', 'County Name', 'State', 'CBSA Number', 'One Unit Limit', 'Two Unit Limit', 'Three Unit Limit', 'Four Unit Limit']
BASE = [855400, 1095250, 1323900, 1645350]
CEILING = [1283100, 1642875, 1985850, 2468025]

def row(limits=BASE, state='06', county='001', cbsa='99999'):
    return [state, county, 'EXAMPLE COUNTY', 'CA', cbsa] + [str(v) for v in limits]

def data(rows, header=HEADER):
    out = io.StringIO(newline='')
    writer = csv.writer(out)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode()

def cli(args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(args)
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()

def cli_data(raw, args=None):
    with patch('builtins.open', return_value=io.BytesIO(raw)):
        return cli((args or []) + ['memory.csv'])

def checks(result, check, severity=None):
    return [f for f in result.findings if f['check_id'] == check and (severity is None or f['severity'] == severity)]

class CheckerTests(unittest.TestCase):
    def assert_data_exit(self, rows, expected, header=HEADER):
        code, out, err = cli_data(data(rows, header), ['--json'])
        self.assertEqual((code, err), (expected, ''))
        self.assertEqual(json.loads(out)['status'], 'fail' if expected else 'pass')

    def sample(self, name):
        path = 'samples/' + name
        return parse(path, Path(path).read_bytes())
    def changed(self, limits, state='06'):
        rows = [row(), row(limits, state, '002'), row(county='003')]
        result = parse('x', data(rows))
        self.assert_data_exit(rows, int(any(f['severity'] == 'error' for f in result.findings)))
        return result
    def test_layout_2027_sample_passes(self):
        r = self.sample('layout-2027.csv'); self.assertEqual(r.layout, 'spaced-text-money'); self.assertEqual(len(r.findings), 1)
        code, out, err = cli(['--json', 'samples/layout-2027.csv']); self.assertEqual((code, err), (0, '')); self.assertEqual(json.loads(out)['summary'], dict(files=1, errors=0, warnings=0, infos=1))
        raw = Path('samples/layout-2027.csv').read_bytes(); self.assertIn(b'\r\n', raw); self.assertIn(b'One-Unit\nLimit', raw); self.assertEqual(raw.count(b'\r\n'), 13)
    def test_layout_2025_sample_passes(self):
        r = self.sample('layout-2025.csv'); self.assertEqual(r.layout, 'bom-underscore-integer'); self.assertEqual(len(r.findings), 1)
        code, out, err = cli(['--json', 'samples/layout-2025.csv']); self.assertEqual((code, err), (0, '')); self.assertEqual(json.loads(out)['summary'], dict(files=1, errors=0, warnings=0, infos=1))
    def test_cbsa_split_sample_warns_only(self):
        r = self.sample('cbsa-split.csv'); f = checks(r, 'cbsa', 'warning'); self.assertEqual(len(f), 1)
        code, out, err = cli(['--json', 'samples/cbsa-split.csv']); self.assertEqual((code, err), (0, '')); self.assertEqual(json.loads(out)['summary'], dict(files=1, errors=0, warnings=1, infos=1))
        for text in ('NORTH BAY', 'SOUTH BAY', '$1,283,100', '$855,400', 'question 14', 'not published'): self.assertIn(text, f[0]['message'])
    def test_mixed_money_styles_warns(self):
        a = row(); a[5] = '$855,400 '; self.assert_data_exit([a], 0); r = parse('x', data([a])); self.assertEqual(r.layout, 'mixed'); self.assertEqual(len(checks(r, 'layout', 'warning')), 1)
    def test_not_multiple_of_25_fails(self): self.assertTrue(checks(self.changed([855410]+BASE[1:]), 'rules', 'error'))
    def test_non_monotone_two_unit_below_one_unit_fails(self): self.assertTrue(any('monotone' in f['message'] for f in checks(self.changed([855400, 800000]+BASE[2:]), 'rules')))
    def test_baseline_row_two_unit_1095260_fails(self):
        f = checks(self.changed([855400,1095260]+BASE[2:]), 'rules'); self.assertEqual(len(f), 3)
    def test_baseline_row_two_unit_1095275_isolates_multiple_of_50(self):
        f = checks(self.changed([855400,1095275]+BASE[2:]), 'rules'); self.assertTrue(any('multiple of 50' in x['message'] for x in f)); self.assertFalse(any('multiples of 25' in x['message'] for x in f))
    def test_one_unit_below_baseline_fails(self): self.assertTrue(any('below baseline' in f['message'] for f in checks(self.changed([800000]+BASE[1:]), 'rules')))
    def test_contiguous_above_ceiling_fails(self): self.assertGreaterEqual(len(checks(self.changed([1300000,1700000,2000000,2500000]), 'rules')), 2)
    def test_alaska_at_contiguous_baseline_fails(self): self.assertTrue(any('statutory' in f['message'] for f in checks(self.changed(BASE, '02'), 'rules')))
    def test_statutory_above_225_percent_fails(self): self.assertTrue(any('statutory' in f['message'] for f in checks(self.changed([1924675,2000000,2100000,2200000], '15'), 'rules')))
    def test_statutory_multi_unit_above_225_percent_fails(self):
        f = checks(self.changed([1924650,5000000,6000000,7000000], '02'), 'rules')
        self.assertEqual(sum('statutory area' in x['message'] and '-unit limit' in x['message'] for x in f), 3); self.assertFalse(any('one-unit' in x['message'] for x in f))
    def test_statutory_multi_unit_below_150_percent_fails(self):
        f = checks(self.changed([1283100,1095250,1323900,1645350], '15'), 'rules')
        self.assertEqual(sum('statutory area' in x['message'] for x in f), 3)
    def test_statutory_ceiling_and_baseline_rows_pass(self):
        for limits in ([1924650,2464300,2978775,3702025], [1283100,1642875,1985850,2468025]):
            for s in ('02','15','66','78'): self.assertFalse(checks(self.changed(limits, s), 'rules', 'error'), (limits, s))
    def test_statutory_multi_unit_ceiling_rounds_down_to_25(self):
        # 225% of the two-unit baseline $1,095,250 is $2,464,312.50; FHFA rounds down to $2,464,300.
        for s in ('02','15','66','78'):
            f = checks(self.changed([1924650,2464325,2978775,3702025], s), 'rules')
            self.assertEqual([x['message'] for x in f], ['statutory area two-unit limit is outside 150% to 225% of baseline'], s)
            self.assertFalse(checks(self.changed([1924650,2464300,2978775,3702025], s), 'rules'), s)
    def test_statutory_four_unit_ceiling_rounds_down_to_25(self):
        # 225% of the four-unit baseline $1,645,350 is $3,702,037.50; $3,702,050 is over the floored limit.
        f = checks(self.changed([1924650,2464300,2978775,3702050], '15'), 'rules')
        self.assertEqual([x['message'] for x in f], ['statutory area four-unit limit is outside 150% to 225% of baseline'])
    def test_non_statutory_territories_as_and_mp(self):
        for s in ('60','69'):
            self.assertFalse(checks(self.changed(BASE, s), 'rules')); self.assertTrue(checks(self.changed([1300000,1700000,2000000,2500000], s), 'rules'))
    def test_ceiling_row_hera_multiplier_instead_of_150_percent_fails(self): self.assertTrue(checks(self.changed([1283100,1642650,1985850,2468025]), 'ceiling-row', 'error'))
    def test_intermediate_high_cost_hera_drift_warns_only(self):
        r = self.changed([1000000,1281000,1547475,1923125]); self.assertTrue(checks(r, 'ceiling-row', 'warning')); self.assertFalse(checks(r, 'rules', 'error')); self.assertIn('local medians', checks(r, 'ceiling-row')[0]['message'])
    def test_duplicate_county_key_fails(self):
        rows = [row(state='1',county='1'), row(state='01',county='001')]
        self.assert_data_exit(rows, 1)
        self.assertTrue(any('duplicate county' in f['message'] for f in checks(parse('x', data(rows)), 'layout')))
    def test_short_and_long_rows_fail(self):
        for bad in (row()[:-1], row()+['extra']):
            self.assert_data_exit([bad], 1); self.assertTrue(checks(parse('x', data([bad])), 'layout', 'error'))
    def test_blank_cell_fails(self):
        a = row(); a[2] = ' '; self.assert_data_exit([a], 1); self.assertTrue(checks(parse('x', data([a])), 'layout', 'error'))
    def test_invalid_money_letter_O_zero_and_unicode_fail(self):
        for value in ('$85,54O','$0','0','$855,,400','²50'):
            a = row(); a[5] = value; self.assert_data_exit([a], 1); self.assertTrue(checks(parse('x', data([a])), 'layout', 'error'))
    def test_invalid_fips_and_cbsa_fail_safely(self):
        a = row(); a[0:2] = ['x','x']; a[4] = '1234'; self.assert_data_exit([a], 1); self.assertEqual(len(checks(parse('x', data([a])), 'layout', 'error')), 3)
    def test_large_integer_money_and_overrides(self):
        digits = '1' + '0' * 4300
        rows = [row([digits] * 4)]
        code, out, err = cli_data(data(rows), ['--json'])
        self.assertEqual((code, err), (0, ''))
        metadata = json.loads(out)['files'][0]
        value = int(digits)
        self.assertEqual(metadata['baseline'], value)
        self.assertEqual(metadata['ceiling'], ((3 * value + 25) // 50) * 25)
        ceiling_digits = '2' + '0' * 4300
        code, out, err = cli_data(data(rows), ['--json', '--baseline', digits, '--ceiling', ceiling_digits])
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(json.loads(out)['files'][0]['ceiling'], 2 * value)
        long_field = '0' * 131072 + '855400'
        self.assert_data_exit([row([long_field] + BASE[1:])], 0)
    def test_duplicate_and_extra_columns_fail(self):
        for h, extra in ((HEADER+[HEADER[0]], '06'), (HEADER+['Other'], 'x')):
            self.assert_data_exit([row()+[extra]], 1, h)
            self.assertTrue(any(f['row']==1 and f['severity']=='error' for f in parse('x', data([row()+[extra]],h)).findings))
        h = ['_'+x.replace(' ','_')+'_' for x in HEADER]; self.assertFalse(checks(parse('x',data([row()],h)), 'layout','error'))
    def test_header_only_and_zero_valid_limit_rows_fail_safely(self):
        for rows in ([], [row(['bad']*4)]):
            code, out, err = cli_data(data(rows), ['--json']); self.assertEqual((code, err), (1, '')); self.assertIsNone(json.loads(out)['files'][0]['baseline']); self.assertIsNone(json.loads(out)['files'][0]['ceiling'])
            r = parse('x',data(rows)); self.assertIsNone(r.baseline); self.assertIsNone(r.ceiling); self.assertTrue(checks(r,'layout','error'))
    def test_cbsa_99999_ignored(self): self.assertFalse(checks(parse('x',data([row(),row(CEILING,county='002')])), 'cbsa'))
    def test_pair_falling_limit_fails(self):
        code, out, err = cli(['--json', '--pair', 'samples/pair-2026-base.csv', 'samples/pair-2027-fall.csv']); self.assertEqual((code, err), (1, '')); self.assertEqual(json.loads(out)['pair']['fell'], 1)
        p, f = compare(self.sample('pair-2026-base.csv'),self.sample('pair-2027-fall.csv')); self.assertEqual(p['fell'],1); self.assertEqual(len([x for x in f if x['severity']=='error']),4)
    def test_pair_ct_planning_regions_warns_only(self):
        code, out, err = cli(['--json', '--pair', 'samples/pair-2025-ct.csv', 'samples/pair-2026-ct.csv']); self.assertEqual((code, err), (0, '')); self.assertEqual(json.loads(out)['summary']['warnings'], 1)
        p,f = compare(self.sample('pair-2025-ct.csv'),self.sample('pair-2026-ct.csv')); self.assertEqual([p[k] for k in ('matched','rose','unchanged','fell')],[2,1,1,0]); self.assertIn('Connecticut county-to-planning-region replacement in 2026',f[-1]['message'])
    def test_pair_non_ct_key_drift_warns_without_ct_note(self):
        _,f = compare(parse('a',data([row()])),parse('b',data([row(county='002')]))); self.assertNotIn('Connecticut',f[-1]['message'])
    def test_cli_baseline_and_ceiling_overrides(self):
        for flags, expected in ((['--baseline', '800000'], 1200000), (['--baseline', '800000', '--ceiling', '1300000'], 1300000)):
            code, out, err = cli_data(data([row()]), ['--json'] + flags)
            self.assertEqual((code, err), (0, ''))
            metadata = json.loads(out)['files'][0]
            self.assertEqual((metadata['baseline'], metadata['ceiling']), (800000, expected))
    def test_json_output_schema_single_and_pair(self):
        for args in (['--json','samples/layout-2027.csv'],['--json','--pair','samples/pair-2025-ct.csv','samples/pair-2026-ct.csv']):
            code,out,err = cli(args); self.assertEqual((code, err), (0, '')); obj=json.loads(out)
            self.assertEqual(set(obj), {'mode','status','files','findings','summary'} | ({'pair'} if '--pair' in args else set()))
            self.assertEqual(obj['mode'], 'pair' if '--pair' in args else 'single'); self.assertEqual(obj['status'], 'pass')
            for item in obj['files']: self.assertEqual(set(item), {'path','layout','rows','baseline','ceiling'})
            for item in obj['findings']: self.assertEqual(set(item), {'file','row','check_id','severity','message'})
            self.assertEqual(set(obj['summary']), {'files','errors','warnings','infos'})
            if '--pair' in args: self.assertEqual(set(obj['pair']), {'old_file','new_file','matched','rose','unchanged','fell','only_in_old','only_in_new'})
    def test_fatal_exit_2_inputs(self):
        for raw in (b'', b'\xef\xbb\xbf  \n', b'\x00', b'\xff', b'a,b\n'):
            code, out, err = cli_data(raw); self.assertEqual(code, 2); self.assertEqual(out, ''); self.assertTrue(err)
        for path in ('samples/empty.csv','samples/missing-column.csv','samples/no-such-file'):
            code,out,err=cli([path]); self.assertEqual(code,2); self.assertFalse(out); self.assertTrue(err)
        code, out, err = cli(['samples/layout-2027.csv', 'samples/empty.csv']); self.assertEqual(code, 2); self.assertEqual(out, ''); self.assertTrue(err)
    def test_cli_option_errors_exit_2(self):
        for args in ([],['--bogus'],['--j','samples/layout-2027.csv'],['--pair','a'],['--pair','a','b','c'],['--pair','--baseline','1','a','b'],['--pair','--ceiling','1','a','b'],['--baseline','0','a'],['--baseline','abc','a'],['--ceiling','-5','a']):
            code,out,err=cli(args); self.assertEqual(code,2); self.assertFalse(out); self.assertTrue(err)

if __name__ == '__main__': unittest.main()
