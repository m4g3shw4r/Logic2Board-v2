"""Replay both existing datasheet routes offline against the frozen Pilot 1 corpus.

The component parser receives only the original path in an isolated 30-second
worker. Its output is never repaired with reference labels or generic CAD data.
The existing knowledge adapter is evaluated independently. Exit 1 means a product
capability failed; exit 2 means the replay itself could not complete.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

# Direct script execution needs this repository's imports, not a global install.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.library.pilot_evaluation import (  # noqa: E402
    POLICY,
    _hash_file,
    _inside,
    _write_new,
    load_source,
    read_json,
)
from src.library.pilot_evaluation import main as navigation_main  # noqa: E402

WORKER = """from pathlib import Path
import sys
from unittest.mock import patch
from src.library.extract import extract_datasheet_data
from src.library.pilot_evaluation import _offline
with patch('socket.socket.connect', _offline), patch('socket.getaddrinfo', _offline):
    print(extract_datasheet_data(Path(sys.argv[1])).model_dump_json(indent=2))
"""


def score_component(reference: dict, raw: dict) -> dict:
    """Compare the untouched regex-parser record with the provisional pin reference.

    Return separate mapping, count, applicability, dimension and citation results.
    Missing source citations or dimensions remain failures or undetermined stages.
    """
    expected = reference['asset']['pins']
    pins = raw.get('pin_table') or []
    actual = {pin['number']: pin['name'] for pin in pins}
    correct = sum(actual.get(number) == name for number, name in expected.items())
    dimensions = raw.get('package_dimensions_mm')
    return dict(
        route='Existing src.library.extract.extract_datasheet_data on the pinned original; no label input',
        terminal_mapping=dict(status='PASS' if correct == len(expected) and len(actual) == len(expected) and len(pins) == len(actual) else 'FAIL',
                              correct=correct, required=len(expected), reported=len(pins), actual=actual,
                              missing_identifiers=sorted(set(expected) - set(actual)), unexpected_identifiers=sorted(set(actual) - set(expected)),
                              duplicate_identifiers=len(pins) - len(actual)),
        pin_count=dict(status='PASS' if raw.get('pin_count') == len(expected) else 'FAIL', expected=len(expected), actual=raw.get('pin_count')),
        applicability=dict(status='UNDETERMINED', reported_package=raw.get('package'),
                           reason='A family/package string does not bind the exact DDCR orderable, DDC drawing revision or six-pin applicability'),
        dimensions=dict(status='FAIL' if not dimensions else 'UNDETERMINED', raw=dimensions,
                        reason='No complete, cited body/lead/land geometry with minimum/nominal/maximum distinctions was established'),
        source_binding=dict(status='FAIL', cited_terminals=0, required=len(expected),
                            reason='The existing parser emits no page/offset/region citations. Name-based type inference is not a source-backed electrical function.'),
        asset_generation=dict(status='UNDETERMINED', attempted=False, valid_real_candidates=0,
                              reason='Parser mapping/applicability/geometry prerequisites failed. No skeleton, generic IPC package table, curated profile or CAD download fills these gaps.'),
        native_asset_validation=dict(status='UNDETERMINED', attempted=False,
                                     reason='No valid real-part asset exists to load in KiCad 10. Semantic negative controls do not test native file loading.'),
    )


def main(argv: list[str] | None = None) -> int:
    """Execute a fresh two-route replay from explicit sources; never acquire bytes."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--corpus', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reference-sha', required=True)
    parser.add_argument('--freeze', default='freeze.v2.json')
    args = parser.parse_args(argv)
    try:
        if args.output.exists():
            raise ValueError('Use a fresh output directory; previous evidence is immutable')
        source, _, _ = load_source(args.corpus)
        result = navigation_main(['--corpus', str(args.corpus), '--output', str(args.output / 'navigation'),
                                  '--reference-sha', args.reference_sha, '--freeze', args.freeze])
        if result == 2:
            return 2
        original = _inside(args.corpus, source['acquisition']['original'])
        command = [sys.executable, '-c', WORKER, str(original)]
        started = time.monotonic()
        with (args.output / 'component-parser.json').open('xb') as output, (args.output / 'component-parser.log').open('xb') as log:
            worker = subprocess.run(command, stdout=output, stderr=log, timeout=30, check=False)
        _write_new(args.output / 'component-worker-command.json', dict(command=command, timeout_seconds=30,
                   exit_code=worker.returncode, seconds=time.monotonic() - started))
        if worker.returncode:
            raise ValueError('Component parser failed operationally; inspect component-parser.log')
        raw = read_json(args.output / 'component-parser.json')
        # The worker has exited before reference answers enter this process.
        freeze = read_json(_inside(args.corpus, args.freeze))
        name = next(name for name in freeze['files'] if name.startswith('reference.'))
        if _hash_file(_inside(args.corpus, name), POLICY['json_bytes']) != args.reference_sha:
            raise ValueError('Reference changed during component worker')
        reference = read_json(_inside(args.corpus, name))
        component = score_component(reference, raw)
        navigation = read_json(args.output / 'navigation/evaluation.json', POLICY['report_bytes'])
        load_source(args.corpus)
        failed = any(d['case_outcomes'].get('FAIL', 0) for d in navigation['dimensions'].values()) or any(
            value.get('status') == 'FAIL' for value in component.values() if isinstance(value, dict))
        report = dict(schema='pilot1-combined-baseline-v1', source_sha256=source['acquisition']['sha256'],
                      reference_sha256=args.reference_sha, knowledge_route=navigation['dimensions'], component_route=component,
                      operational_failures=navigation['operational_failures'], product_pilot_status='FAIL' if failed else 'UNDETERMINED',
                      raw_component_output='component-parser.json', knowledge_evaluation='navigation/evaluation.json',
                      production_eligibility=False, qualification='R1 remains unconditionally closed; independent engineering review is pending')
        _write_new(args.output / 'combined-evaluation.json', report)
        print(json.dumps(component, indent=2))
        return 1 if failed else 0
    except (ValueError, OSError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print(type(error).__name__ + ': ' + str(error), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
