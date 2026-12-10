"""Read-only audit of the one historical custom drafting-standard record.

The fixed archive identity makes this a reproducible evidence check, not an
import interface and not acceptance for other files, revisions or workflows.
"""
import argparse
from collections import Counter
import hashlib
import io
import json
import ntpath
from pathlib import Path
import zipfile

ARCHIVE_SHA256 = '2f079f87237ca88d27698d069489ba40818b53a9e083b70a01be920aed188c47'
SOURCE_SHA256 = 'c158ba0270ae54dae73606254bf56850c20f919cfeaa52817023983f9a47d573'
EXPORT_SHA256 = '4dbe1154c6fd308afd1183529ba1f6106f0fa23fdfc0028a06d8cb78f0b7b055'
DRAWING_SHA256 = ('3e5304b31005ae7bd16175c42c3128a02c742105de91289c3888fe17e6d231d0',
                  'f2eab0ff05fb934af030be56087e772c7bb67ff0b20309bce1dd8f50cf774147')
PREFIX = 'swcli-uppercase-import-5d24592-run1/'
CUSTOM_NAME = 'SWCLI_UI_Seed'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def paired_trace(rows, label):
    require(len(rows) % 2 == 0, label + ' trace has incomplete call pair')
    for begin, end in zip(rows[::2], rows[1::2]):
        require(begin.get('phase') == 'begin' and end.get('phase') == 'end'
                and begin.get('call') == end.get('call'), label + ' trace call pair differs')
    return Counter(row['call'] for row in rows[::2])


def audit_records(outer, report, driver, outer_trace, child_trace, files):
    require(outer.get('success') is True and outer.get('full_acceptance_eligible') is False
            and outer.get('cleanup_errors') == [] and outer.get('host', {}).get('revision') == '33.5.0',
            'outer record is not the bounded successful observation')
    require(driver.get('success') is True and driver.get('child_exit_code') == 0
            and driver.get('child_cleanup_errors') == [] and driver.get('trace_error_records') == 0
            and driver.get('host_termination_attempted') is False
            and driver.get('child_termination_attempted') is False,
            'worker result or cleanup differs')
    require(report.get('success') is True and report.get('stage') == 'standards-custom'
            and report.get('full_acceptance_eligible') is False and report.get('cleanup_errors') == []
            and report.get('global_preference_setter_calls') == 0
            and report.get('remaining_registered_test_documents') == [], 'custom report differs')
    outer_calls = paired_trace(outer_trace, 'outer')
    child_calls = paired_trace(child_trace, 'child')
    require(outer_calls['ExitApp'] == 1 and outer_calls['WaitForOwnedProcess'] == 1,
            'owned-host exit/wait trace missing')
    require(driver.get('trace_complete_records') == len(child_trace), 'worker trace length differs')
    require(sha256(files['original']) == sha256(files['staged']) == SOURCE_SHA256,
            'original or staged source SHA differs')
    require(sha256(files['export']) == EXPORT_SHA256, 'export SHA differs')
    cases = report.get('cases')
    require(type(cases) is list and len(cases) == 2, 'expected two independent drawings')
    expected = (('custom-input', SOURCE_SHA256), ('custom-export-replay', EXPORT_SHA256))
    results = []
    for index, (label, input_sha) in enumerate(expected):
        case = cases[index]
        custom = case['custom']
        require(case.get('kind') == 'drawing' and case.get('success') is True
                and custom.get('success') is True and custom.get('name') == CUSTOM_NAME,
                label + ' case status differs')
        require(custom.get('input', {}).get('sha256') == input_sha
                and custom.get('load_calls') == 1 and custom.get('load_return') is True
                and custom.get('mutation') == {'attempted': True, 'may_have_changed': True},
                label + ' import evidence differs')
        require(child_calls[label + '.LoadDraftingStandard.once'] == 1, label + ' native load trace differs')
        if index == 0:
            require(custom.get('export_calls') == 1 and custom.get('export_return') is True
                    and custom.get('export', {}).get('sha256') == EXPORT_SHA256
                    and custom.get('uppercase_witness', {}).get(label + '.after-export') is True
                    and custom.get(label + '.after-export', {}).get('name') == CUSTOM_NAME
                    and child_calls[label + '.after-export.uppercase.GetUserPreferenceToggle'] == 1
                    and child_calls[label + '.SaveDraftingStandard.once'] == 1,
                    'first native export evidence differs')
        else:
            require(custom.get('export_calls') == 0, 'replay unexpectedly exported')
        witness = custom['uppercase_witness']
        stages = ('before', 'after', 'saved-profile', 'readonly-profile')
        for stage in stages:
            key = label + '.' + stage
            require(witness.get(key) is (stage != 'before'), key + ' uppercase witness differs')
            require(custom[key]['name'] == ('GB' if stage == 'before' else CUSTOM_NAME), key + ' name differs')
            require(child_calls[key + '.uppercase.GetUserPreferenceToggle'] == 1,
                    key + ' native witness trace differs')
        require(custom.get('after') == custom.get('final') == custom.get('saved_profile')
                == custom.get('readonly_profile') and type(custom.get('after')) is dict,
                label + ' fixed profile did not persist')
        for profile in ('after', 'saved_profile', 'readonly_profile'):
            standard = custom[profile]['standard']
            require(type(standard.get('native_value')) is int and standard['native_value'] == 7,
                    label + ' observed native integer differs')
        # The historical private reader labelled integer 7 as GB; the explicit
        # native name above is evidence that this was a custom loaded identity.
        saved = custom['saved']
        require(saved.get('sha256') == DRAWING_SHA256[index]
                and sha256(files['drawing' + str(index)]) == DRAWING_SHA256[index], label + ' saved drawing SHA differs')
        save = saved['save']
        require(save.get('ok') is True and save.get('api_saved') is True
                and save.get('save_errors') == save.get('save_warnings') == 0, label + ' save failed')
        reopen = next((item for item in report.get('reopens', []) if item.get('identity') == label + '-readonly'), None)
        require(reopen is not None and reopen.get('native_read_only') is True
                and reopen.get('native_view_only') is False and reopen.get('native_modified') is False
                and reopen.get('native_type') == 3 and reopen.get('open', {}).get('ok') is True
                and ntpath.normcase(reopen['native_path']) == ntpath.normcase(saved['path']),
                label + ' actual read-only reopen differs')
        results.append({'case': label, 'input_sha256': input_sha, 'drawing_sha256': saved['sha256'],
                        'uppercase_before': False, 'uppercase_after_and_reopen': True,
                        'loaded_native_name': CUSTOM_NAME, 'native_integer': 7, 'actual_read_only_reopen': True})
    return {'success': True, 'scope': 'one historical private native fixture and its exported replay',
            'full_acceptance_eligible': False, 'host_wait_completed': True,
            'host_numeric_exit_code_verified': False, 'cases': results}


def audit_archive(path):
    data = path.read_bytes()
    require(sha256(data) == ARCHIVE_SHA256, 'historical archive SHA differs')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = {}
        for item in archive.infolist():
            name = item.filename.replace('\\', '/')
            require(name not in names, 'duplicate normalized archive member')
            names[name] = item
        def read(name):
            require(name in names and not names[name].is_dir(), 'required archive member missing: ' + name)
            return archive.read(names[name])
        def record(name):
            return json.loads(read(PREFIX + name).decode('utf-8-sig'))
        def trace(name):
            return [json.loads(line) for line in read(PREFIX + name).decode('utf-8-sig').splitlines()]
        files = {'original': read('SWCLI_UI_Seed.sldstd'),
                 'staged': read(PREFIX + 'custom/staged-input/SWCLI_UI_Seed.sldstd'),
                 'export': read(PREFIX + 'custom/exported-standard/SWCLI_UI_Seed.sldstd')}
        for index, suffix in enumerate(('custom-input-changed.SLDDRW', 'custom-export-replay-changed.SLDDRW')):
            matches = [name for name in names if name.startswith(PREFIX + 'custom/') and name.endswith(suffix)]
            require(len(matches) == 1, 'saved drawing archive member ambiguous')
            files['drawing' + str(index)] = read(matches[0])
        return audit_records(record('report.json'), record('custom/report.json'), record('custom-driver/driver.json'),
                             trace('trace.jsonl'), trace('custom/trace.jsonl'), files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit_archive(args.archive), indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
