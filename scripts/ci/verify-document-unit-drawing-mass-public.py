"""Public CLI, SDK and MCP acceptance of the two audited drawing mass edges."""

import importlib.util
from pathlib import Path


spec = importlib.util.spec_from_file_location(
    '_unit_write_gate', Path(__file__).with_name('verify-document-unit-writes.py'))
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

if __name__ == '__main__':
    gate.public.main(run_profile=gate.run_drawing_mass, gate_type=gate.WriteGate)
