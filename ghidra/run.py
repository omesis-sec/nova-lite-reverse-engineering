"""Runs the whole sequence: python run.py <dongle|controller> <ghidra-folder> <app.bin> <output-folder>

Needs Ghidra with the patched JieLi module (see README.md) and JDK 21 (JAVA_HOME or the one Ghidra already uses).
The result is decomp_all.c in the output folder; the Ghidra project is saved in its "project" subfolder.
"""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = "0x01E00120"
MERGE = """0x01E04F8C 0x01E0DE2A clear:0x01E0DFE2 clear:0x01E0E5E0 disasm:0x01E0DFE0 force:0x01E0566C force:0x01E0557E
    force:0x01E06426 force:0x01E06904 force:0x01E0DFF0 force:0x01E0E000 force:0x01E0E152 force:0x01E0E18E force:0x01E0E1EC""".split()
MERGE_AGAIN = "force:0x01E052B6 force:0x01E05330 force:0x01E05760 force:0x01E05B70 force:0x01E06778 force:0x01E06A4E".split()
ZONE = ["0x01E49000", "0x01E52000"]  # controller: tables that look like code


def steps(fw, cfg, out):
    """The scripts of stage A (after Ghidra's analysis) and of stage B (saved project, without analysis)."""
    def rep(name):
        return out / f"{name}.csv"

    names = ["ApplySymbols", HERE.parent / "symbols", fw]
    if fw == "dongle":
        a = [["SeedCode"],
             ["FixSwitchTables", rep("switch_tables_1"), cfg / "switch_overrides.csv"],
             ["MergeFragments", rep("merge_fragments_1"), *MERGE],
             ["RepairFlowConflicts", rep("flow_conflicts_1")],
             ["FixRomTailCalls", "0x00106000", "0x00107000"],
             ["NameFromLogs", out, cfg]]
        repair = [["FixTailThunks", rep("tail_thunks")],
                  ["RemoveSwitchFunctions", rep("switch_functions_2")],
                  ["FixSwitchTables", rep("switch_tables_2"), cfg / "switch_overrides.csv"],
                  ["MergeFragments", rep("merge_fragments_2"), *MERGE, *MERGE_AGAIN],
                  ["RepairFlowConflicts", rep("flow_conflicts_2")],
                  # Merging drops the jump tables of the fragments.
                  ["FixSwitchTables", rep("switch_tables_3"), cfg / "switch_overrides.csv"],
                  ["FixRomTailCalls", "0x00100000", "0x00107000"]]
        log, export = "log_printf:0", "ExportDecomp"
    else:
        a = [["SeedCtrl", out],
             ["FixSwitchTablesCtrl", rep("switch_tables_1")],
             ["NameFromLogsCtrl", out, cfg],
             ["CleanFalseFunctions", *ZONE, rep("false_functions_1"), "0x01E49B48", "0x01E51B7E"],
             ["RedisassembleClean", out / "redisassemble_1.txt"],
             ["CleanFalseFunctions", *ZONE, rep("false_functions_2"), "global"],
             ["RedisassembleClean", out / "redisassemble_2.txt"],
             ["CleanFalseFunctions", *ZONE, rep("false_functions_3"), "global"]]
        repair = [["FixTailThunks", rep("tail_thunks")],
                  ["FixRepGpr", rep("rep_gpr")],
                  ["RemoveSwitchFunctions", rep("switch_functions_2")],
                  ["CleanFalseFunctions", *ZONE, rep("false_functions_4"), "global"],
                  ["FixSwitchTablesCtrl", rep("switch_tables_4"), cfg / "switch_overrides.csv"],
                  ["FixRomTailCalls", "0x00110000", "0x00113000"]]
        log, export = "ctrl_log_printf:0", "ExportDecompCtrl"
    b = [["FixLostFlows", rep("lost_flows_1")]]
    if fw == "controller":
        # RedisassembleClean loses the code that only a jump table reaches. The tables come back first without the
        # overrides, because some of those are inside the recovered code.
        b = [["FixSwitchTablesCtrl", rep("switch_tables_2")],
             ["FixSwitchTablesCtrl", rep("switch_tables_3"), cfg / "switch_overrides.csv"],
             *b, ["FixIfContext", rep("if_context")]]
    b += [["RemoveSwitchFunctions", rep("switch_functions_1")],
          ["CreateCodeEntries", cfg / "code_entries.csv", rep("code_entries")],
          *repair,
          ["PreferNativeSwitch", rep("switch_native"), "60"],
          ["ApplySfr", cfg / "registers_structs.csv", cfg / "registers_instances.csv", rep("registers")],
          # The names come first because the next scripts look functions up by name, and again after FixParams,
          # which rebuilds the parameter lists.
          names,
          ["ApplySignatures", cfg / "signatures_r1.csv", "medium", rep("signatures")],
          ["ApplyCallFacts", cfg / "call_facts.csv"],
          ["FixParams", cfg, rep("params_fixed"), rep("params_remap")],
          ["FixReturns", rep("returns_fixed")],
          names,
          ["FormatCalls", rep("format_calls"), log, "log_with_level:1"],
          ["FixLostFlows", rep("lost_flows_2")],
          [export, out, "60"]]
    return a, b


def headless(ghidra, args, log):
    tool = ghidra / "support" / ("analyzeHeadless.bat" if os.name == "nt" else "analyzeHeadless")
    cmd = [str(x) for x in (tool, *args)]
    if os.name == "nt":
        cmd = " ".join(f'"{x}"' for x in cmd)  # a .bat file splits unquoted arguments at ";"
    with open(log, "w", encoding="utf-8", errors="replace") as f:
        code = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT).returncode
    text = log.read_text(encoding="utf-8", errors="replace")
    # A script error does not change Ghidra's exit code.
    if code or "REPORT SCRIPT ERROR" in text or "SCRIPT ERROR" in text:
        sys.exit(f"Ghidra reported an error (exit code {code}); see {log}")


def main():
    if len(sys.argv) != 5 or sys.argv[1] not in ("dongle", "controller"):
        sys.exit(__doc__)
    fw = sys.argv[1]
    ghidra, app, out = (Path(x).resolve() for x in sys.argv[2:])
    cfg = HERE / "config" / fw
    project = out / "project"
    project.mkdir(parents=True, exist_ok=True)
    scripts = f"{HERE / 'scripts' / 'common'};{HERE / 'scripts' / fw}"
    stage_a, stage_b = steps(fw, cfg, out)
    for name, stage in (("a", stage_a), ("b", stage_b)):
        lines = ["\t".join([s[0] + ".java", *map(str, s[1:])]) for s in stage]
        (out / f"steps_{name}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Stage A: import, analysis and flow repairs")
    headless(ghidra, [project, fw, "-import", app, "-overwrite", "-loader", "BinaryLoader", "-loader-baseAddr", BASE,
                      "-processor", ("q32s" if fw == "dongle" else "pi32v2") + ":LE:32:default", "-scriptPath", scripts,
                      "-preScript", "SetupDongle.java" if fw == "dongle" else "SetupCtrl.java", cfg, app,
                      "-postScript", "RunSteps.java", out / "steps_a.txt"], out / "stage_a.log")
    print("Stage B: repairs, names and export")
    headless(ghidra, [project, fw, "-process", app.name, "-noanalysis", "-scriptPath", scripts,
                      "-postScript", "RunSteps.java", out / "steps_b.txt"], out / "stage_b.log")
    print(f"Done: {out / 'decomp_all.c'}")


if __name__ == "__main__":
    main()
