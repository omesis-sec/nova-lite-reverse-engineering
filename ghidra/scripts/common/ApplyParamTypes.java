// @category NovaLite
// -postScript ApplyParamTypes.java <param_types.csv> <high|medium> <report.csv>
// Gives function parameters a pointer-to-structure type and a name (naming/param_types_r*.csv,
// columns addr,function,param_index,param_name,struct,confidence,evidence). param_index counts from 1. The
// structures are the ones ApplyGlobals created in category /NovaLite from naming/structs_r*.csv, so this script runs
// after ApplyGlobals and ApplySignatures. A row is applied only when the function still has the expected name and
// has at least param_index parameters. A function whose signature was never committed (source DEFAULT) has no
// parameters in the database even though the pseudo-C shows them: for those, the decompiler's own inferred parameters
// are committed first, with the decompiler's types (HighFunctionDBUtil.commitParamsToDatabase), so the count is the
// one the export already shows and is never invented here. The parameter keeps its storage; its type and name change.
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.*;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.pcode.HighFunction;
import ghidra.program.model.pcode.HighFunctionDBUtil;
import ghidra.program.model.symbol.SourceType;

public class ApplyParamTypes extends GhidraScript {
    private static final CategoryPath CAT = new CategoryPath("/NovaLite");

    private static List<Map<String, String>> readCsv(String path) throws IOException {
        String s = Files.readString(new File(path).toPath(), StandardCharsets.UTF_8);
        if (!s.isEmpty() && s.charAt(0) == '\uFEFF') s = s.substring(1);
        List<List<String>> rows = new ArrayList<>();
        List<String> row = new ArrayList<>();
        StringBuilder f = new StringBuilder();
        boolean q = false;
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (q) {
                if (c == '"') { if (i + 1 < s.length() && s.charAt(i + 1) == '"') { f.append('"'); i++; } else q = false; }
                else f.append(c);
            } else if (c == '"') q = true;
            else if (c == ',') { row.add(f.toString()); f.setLength(0); }
            else if (c == '\n' || c == '\r') {
                if (c == '\r' && i + 1 < s.length() && s.charAt(i + 1) == '\n') i++;
                row.add(f.toString()); f.setLength(0);
                if (!(row.size() == 1 && row.get(0).isEmpty())) rows.add(row);
                row = new ArrayList<>();
            } else f.append(c);
        }
        if (f.length() > 0 || !row.isEmpty()) { row.add(f.toString()); rows.add(row); }
        List<Map<String, String>> out = new ArrayList<>();
        if (rows.isEmpty()) return out;
        List<String> head = rows.get(0);
        for (int r = 1; r < rows.size(); r++) {
            Map<String, String> m = new HashMap<>();
            for (int k = 0; k < head.size(); k++) m.put(head.get(k).trim(), k < rows.get(r).size() ? rows.get(r).get(k).trim() : "");
            out.add(m);
        }
        return out;
    }

    private static int rank(String c) {
        switch (c) { case "high": return 3; case "medium": return 2; case "low": return 1; default: return 0; }
    }

    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        DataTypeManager dtm = currentProgram.getDataTypeManager();
        int minimum = rank(a[1]);
        int applied = 0, same = 0, filtered = 0, mismatch = 0, missing = 0, noStruct = 0, noParam = 0, failed = 0, committed = 0;
        DecompInterface di = null;
        try (PrintWriter w = new PrintWriter(new File(a[2]), "UTF-8")) {
            w.println("addr,function,param_index,struct,result");
            for (Map<String, String> r : readCsv(a[0])) {
                String fn = r.get("function"), sname = r.get("struct");
                String key = r.get("addr") + "," + fn + "," + r.get("param_index") + "," + sname;
                if (rank(r.getOrDefault("confidence", "")) < minimum) { filtered++; continue; }
                Address at = toAddr(Long.decode(r.get("addr")));
                Function f = getFunctionAt(at);
                if (f == null) { missing++; w.println(key + ",missing"); continue; }
                if (!f.getName().equals(fn)) { mismatch++; w.println(key + ",name_mismatch(" + f.getName() + ")"); continue; }
                DataType st = dtm.getDataType(CAT, sname);
                if (!(st instanceof Structure)) { noStruct++; w.println(key + ",no_struct"); continue; }
                int idx = Integer.parseInt(r.get("param_index"));
                if (idx > f.getParameterCount() && f.getSignatureSource() == SourceType.DEFAULT) {
                    if (di == null) { di = new DecompInterface(); di.openProgram(currentProgram); }
                    DecompileResults res = di.decompileFunction(f, 120, monitor);
                    HighFunction hf = res == null ? null : res.getHighFunction();
                    if (hf != null && hf.getLocalSymbolMap().getNumParams() >= idx) {
                        try {
                            HighFunctionDBUtil.commitParamsToDatabase(hf, true, HighFunctionDBUtil.ReturnCommitOption.NO_COMMIT, SourceType.ANALYSIS);
                            committed++;
                        } catch (Exception e) { println("not committed: " + f.getName() + " " + e.getMessage()); }
                    }
                }
                if (idx < 1 || idx > f.getParameterCount()) { noParam++; w.println(key + ",no_param(" + f.getParameterCount() + ")"); continue; }
                Parameter p = f.getParameter(idx - 1);
                DataType ptr = new PointerDataType(st, 4, dtm);
                String pname = r.getOrDefault("param_name", "");
                if (p.getDataType().isEquivalent(ptr) && (pname.isEmpty() || p.getName().equals(pname))) {
                    same++; w.println(key + ",same"); continue;
                }
                try {
                    if (f.getSignatureSource() == SourceType.DEFAULT) f.setSignatureSource(SourceType.USER_DEFINED);
                    p.setDataType(ptr, SourceType.USER_DEFINED);
                    if (!pname.isEmpty() && !p.getName().equals(pname)) p.setName(pname, SourceType.USER_DEFINED);
                    applied++; w.println(key + ",applied");
                } catch (Exception e) {
                    failed++; w.println(key + ",failed(" + e.getClass().getSimpleName() + ")");
                }
            }
        } finally {
            if (di != null) di.dispose();
        }
        println("ApplyParamTypes: committed_decompiler_params=" + committed + " applied=" + applied + " same=" + same + " filtered=" + filtered + " mismatch=" + mismatch
            + " missing=" + missing + " no_struct=" + noStruct + " no_param=" + noParam + " failed=" + failed);
    }
}
