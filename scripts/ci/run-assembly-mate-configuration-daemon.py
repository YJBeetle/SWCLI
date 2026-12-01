"""Launch the private configuration probe in the isolated daemon subprocess."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate_support.assembly_mate_configuration_probe import daemon_main

if __name__ == "__main__":
    raise SystemExit(daemon_main(Path(sys.argv[1]).resolve(), sys.argv[2:]))
