"""Choose only exact installed GB templates; never open/probe arbitrary templates."""
import argparse
import hashlib
import json
from pathlib import Path

NAMES = {'part': 'gb_part.prtdot', 'assembly': 'gb_assembly.asmdot', 'drawing': 'gb_a4.drwdot'}


def templates(program_data, installation):
    result = {}
    roots = (Path(installation) / 'data/templates', Path(program_data) / 'SOLIDWORKS')
    for kind, name in NAMES.items():
        # Installation ships gb.drwdot; the per-user folder calls it gb_a4.
        installed_name = 'gb.drwdot' if kind == 'drawing' else name
        explicit = roots[0] / installed_name
        if explicit.is_file() and not explicit.is_symlink():
            result[kind] = str(explicit.resolve())
            continue
        matches = sorted(p for p in roots[1].rglob('*') if p.is_file() and not p.is_symlink()
                         and p.name.casefold() == name and p.parent.name.casefold() == 'templates')
        if len(matches) != 1:
            raise RuntimeError(f'Expected one explicit installed GB {kind} template, found {len(matches)}; no arbitrary fallback')
        result[kind] = str(matches[0].resolve())
    return result


def hosted_mbd_standards_templates(program_data, installation):
    """Fixed installer-provided sources for a private GB initialization fixture."""
    mbd = Path(program_data) / 'SOLIDWORKS' / 'SOLIDWORKS 2025' / 'templates' / 'MBD'
    paths = {'part': mbd / 'part 0001mm and smaller.prtdot',
             'assembly': mbd / 'assembly 0250mm and smaller.asmdot',
             'drawing': Path(installation) / 'data' / 'templates' / 'gb.drwdot'}
    for kind, path in paths.items():
        if not path.is_file() or path.is_symlink() or path.stat().st_size == 0:
            raise RuntimeError(f'Expected fixed hosted {kind} template, unavailable; no arbitrary fallback')
    return {kind: str(path.resolve()) for kind, path in paths.items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--program-data', required=True)
    parser.add_argument('--installation', required=True)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--hosted-mbd-standards', action='store_true')
    args = parser.parse_args(argv)
    report = {'success': False, 'program_data': args.program_data, 'installation': args.installation}
    if args.hosted_mbd_standards:
        report['mode'] = 'hosted-mbd-standards'
    try:
        selected = (hosted_mbd_standards_templates(args.program_data, args.installation)
                    if args.hosted_mbd_standards else templates(args.program_data, args.installation))
        report["selected"] = selected
        if args.hosted_mbd_standards:
            report["sha256"] = {kind: hashlib.sha256(Path(path).read_bytes()).hexdigest()
                                for kind, path in selected.items()}
        print(json.dumps(selected), flush=True)
        report["success"] = True
    except BaseException as error:
        report['failure'] = {'type': type(error).__name__, 'message': str(error)}
        raise
    finally:
        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
