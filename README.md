# cll-county-file-check

Check county conforming loan limit CSV files for shape and arithmetic errors.

[![Checks](https://github.com/bde-labs/cll-county-file-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/cll-county-file-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Dependencies: zero](https://img.shields.io/badge/dependencies-zero-brightgreen) ![License: MIT](https://img.shields.io/badge/license-MIT-blue)

## Quickstart

```sh
uvx --from git+https://github.com/bde-labs/cll-county-file-check cll-county-file-check limits.csv
pipx install git+https://github.com/bde-labs/cll-county-file-check
cll-county-file-check limits.csv
# From a source checkout:
python3 -B -m cll_county_file_check samples/layout-2025.csv
```

Example output:

```text
samples/layout-2025.csv:0 layout info: detected layout bom-underscore-integer (12 data rows)
summary: files=1 errors=0 warnings=0 infos=1 status=pass
```


This offline tool checks CSV file shape and arithmetic only. It is not lending, loan-eligibility, or legal advice. FHFA's published file is the authority. The included county names and rows are invented examples, not FHFA data.

Run `python3 -B -m cll_county_file_check FILE.csv`, add `--json` for JSON, or use `--pair OLD.csv NEW.csv` to compare years. Single-file runs accept positive integer `--baseline` and `--ceiling` overrides. Exit codes are 0 for no errors, 1 for findings with errors, and 2 for invalid input.

The synthetic examples use published baseline and ceiling integers from [FHFA conforming loan limit resources](https://www.fhfa.gov/data/conforming-loan-limit) and the [2025 announcement](https://www.fhfa.gov/news/news-release/fhfa-announces-conforming-loan-limit-values-for-2025), [2026 announcement](https://www.fhfa.gov/news/news-release/fhfa-announces-conforming-loan-limit-values-for-2026), and [2027 announcement](https://www.fhfa.gov/news/news-release/fhfa-announces-conforming-loan-limit-values-for-2027). See the [FHFA conforming loan limit FAQ](https://www.fhfa.gov/document/conforming-loan-limit-faq) for background, including question 14.

Run `bash check` to execute the tests without writing bytecode.

## Contributing

Report problems in [issues](https://github.com/bde-labs/cll-county-file-check/issues) and discuss changes in [discussions](https://github.com/bde-labs/cll-county-file-check/discussions). Run `bash check` before submitting changes.
