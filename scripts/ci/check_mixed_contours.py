"""Replay the two independent native mixed contour sessions."""
import math
from pathlib import Path
import sys

from check_parametric_diagnostics import records, require
from swcli.result_schemas import validate_operation_result


def verify(folder):
    writer, created = records(folder, "mixedwrite01",
        "8d2f279f0ec96c93a272752283f265ae061e8351d251397d9a188b541cafdaf9", 0)
    reader, read = records(folder, "mixedread01",
        "7917b3342b883af1d1196800f68e1ba2b3a02ab9496beac856909684e67ff593", 0)
    key = "93fc073d8205111fc7d3dcbcadc3398f6cedc38590190079bbee07b1be52b66f"
    require(writer != reader and created[-1] == read[-1] == {"complete": True}, "independent sessions")
    save, = [e["saved"] for e in created if "saved" in e]
    require(save["api_saved"] and save["save_errors"] == save["save_warnings"] == 0
            and not save["document_after"]["modified"], "save failed")
    require(dict(source="c562da6734bdf7c1d61224a31a406dd1af888d09fe1edc9bab46308e128cc1c1",
                 closed=key) in created and dict(source=key, closed=key) in read, "file changed")
    mode, = [e["opened"]["open_mode"] for e in read if "opened" in e]
    require(mode["actual_read_only"] and mode["actual"] == "resolved" and not mode["view_only"]
            and dict(stamp=265, final=265, dirty=False) in read, "not clean read-only")
    results = [e["raw"] for e in created if "raw" in e]
    proofs = [e for e in read if "proof" in e]
    require(len(results) == len(proofs) == 2, "missing sketch")
    for result, row, size, area in zip(results, proofs, (6, 2), (400 - 12.5*math.pi, 12.5*math.pi)):
        validate_operation_result("sketch.contour", result)
        dims = result["dimensions"]
        require(result["ok"] and dims["profile"] == "mixed" and len(dims["segments"]) == size
                and math.isclose(dims["signed_area_mm2"], area)
                and result["sketch"]["name"] == row["name"], "wrong sketch")
        validate_operation_result("sketch.contour", dict(result, geometry_verification=row["proof"]))
    print("Mixed contour save and reopen verified.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
