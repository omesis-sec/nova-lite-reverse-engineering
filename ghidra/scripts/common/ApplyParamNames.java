// @category NovaLite
// -postScript ApplyParamNames.java <param_names.csv> <high|medium> <report.csv>
// Names function parameters and optionally gives them a basic type (naming/param_names_r*.csv, columns
// addr,function,param_index,old_name,new_name,new_type,confidence,evidence; param_index counts from 1). A row is
// applied only when the function still has the expected name, has at least param_index parameters (for a signature
// never committed, source DEFAULT, the decompiler's own parameters are committed first, as in ApplyParamTypes) and the
// parameter still has old_name, the name the export shows. new_type may be empty (name only), a basic type (int, uint,
// short, ushort, char, uchar, byte, bool, u8, u16, u32, s8, s16, s32, float), a pointer to one of those or to void
// ("uchar *", "void *"...), "<struct> *" for a structure in /NovaLite, or an enum in /NovaLite/enums. The type must
// have the parameter's current size, so the storage never changes. Runs after ApplyParamTypes and ApplyEnums.
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.*;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.pcode.HighFunction;
import ghidra.program.model.pcode.HighFunctionDBUtil;
import ghidra.program.model.symbol.SourceType;

public class ApplyParamNames extends GhidraScript {
    private static final CategoryPath CAT = new CategoryPath("/NovaLite");
    private static final CategoryPath ENUMS = new CategoryPath("/NovaLite/enums");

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
        switch (c) { case "high": return 2; case "medium": return 1; default: return 0; }
    }

    private DataType basic(String t) {
        switch (t) {
            case "int": case "s32": return IntegerDataType.dataType;
            case "uint": case "u32": return UnsignedIntegerDataType.dataType;
            case "short": case "s16": return ShortDataType.dataType;
            case "ushort": case "u16": return UnsignedShortDataType.dataType;
            case "char": return CharDataType.dataType;
            case "uchar": case "u8": case "byte": return ByteDataType.dataType;
            case "s8": return SignedByteDataType.dataType;
            case "bool": return BooleanDataType.dataType;
            case "float": return FloatDataType.dataType;
            case "void": return VoidDataType.dataType;
            default: return null;
        }
    }

    private DataType resolve(String t, DataTypeManager dtm) {
        t = t.trim();
        if (t.endsWith("*")) {
            String base = t.substring(0, t.length() - 1).trim();
            DataType b = basic(base);
            if (b == null) b = dtm.getDataType(CAT, base);
            if (b == null) return null;
            return new PointerDataType(b, 4, dtm);
        }
        DataType b = basic(t);
        if (b != null) return b;
        return dtm.getDataType(ENUMS, t);
    }

    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        List<Map<String, String>> rows = readCsv(a[0]);
        int minimum = rank(a[1]);
        DataTypeManager dtm = currentProgram.getDataTypeManager();
        int applied = 0, same = 0, filtered = 0, mismatch = 0, missing = 0, noParam = 0, oldDiffers = 0, badType = 0,
            sizeDiff = 0, failed = 0, committed = 0;
        DecompInterface di = null;
        try (PrintWriter w = new PrintWriter(new File(a[2]), "UTF-8")) {
            w.println("addr,function,param_index,new_name,result");
            for (Map<String, String> r : rows) {
                String key = r.get("addr") + "," + r.get("function") + "," + r.get("param_index") + "," + r.get("new_name");
                if (rank(r.getOrDefault("confidence", "")) < minimum) { filtered++; w.println(key + ",filtered"); continue; }
                Function f = getFunctionAt(toAddr(Long.decode(r.get("addr"))));
                if (f == null) { missing++; w.println(key + ",missing"); continue; }
                if (!f.getName().equals(r.get("function"))) { mismatch++; w.println(key + ",name_mismatch(" + f.getName() + ")"); continue; }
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
                if (idx < 1 || idx > f.getParameterCount()) { noParam++; w.println(key + ",no_param"); continue; }
                Parameter p = f.getParameter(idx - 1);
                String newName = r.get("new_name");
                String oldName = r.getOrDefault("old_name", "");
                if (p.getName().equals(newName)) { same++; w.println(key + ",same"); continue; }
                if (!oldName.isEmpty() && !p.getName().equals(oldName)) { oldDiffers++; w.println(key + ",old_name_differs(" + p.getName() + ")"); continue; }
                DataType nt = null;
                String ts = r.getOrDefault("new_type", "");
                if (!ts.isEmpty()) {
                    nt = resolve(ts, dtm);
                    if (nt == null) { badType++; w.println(key + ",bad_type"); continue; }
                    if (nt.getLength() != p.getLength()) { sizeDiff++; w.println(key + ",size_differs"); continue; }
                }
                try {
                    if (f.getSignatureSource() == SourceType.DEFAULT) f.setSignatureSource(SourceType.USER_DEFINED);
                    if (nt != null && !p.getDataType().isEquivalent(nt)) p.setDataType(nt, SourceType.USER_DEFINED);
                    p.setName(newName, SourceType.USER_DEFINED);
                    applied++; w.println(key + ",applied");
                } catch (Exception e) {
                    failed++; w.println(key + ",failed(" + e.getClass().getSimpleName() + ")");
                }
            }
        } finally {
            if (di != null) di.dispose();
        }
        println("ApplyParamNames: committed_decompiler_params=" + committed + " applied=" + applied + " same=" + same
            + " filtered=" + filtered + " mismatch=" + mismatch + " missing=" + missing + " no_param=" + noParam
            + " old_name_differs=" + oldDiffers + " bad_type=" + badType + " size_differs=" + sizeDiff + " failed=" + failed);
    }
}
