// @category NovaLite
// -postScript ApplyEnums.java <naming-dir> <report.csv>
// Creates enum data types and applies them. Reads from <naming-dir>:
//   enums_r*.csv     : enum,size,name,value,evidence          (one row per enumerator; size in bytes 1/2/4)
//   enum_uses_r*.csv : kind,target,index,enum,evidence
//       kind=field  : target=<struct>, index=<offset>       -> struct component at that offset becomes the enum
//       kind=param  : target=<addr>:<function>, index=<n>   -> parameter n (from 1) becomes the enum
//       kind=global : target=<addr>, index=(empty)          -> data at the address becomes the enum
// Runs after ApplyGlobals/ApplyFieldPointers/ApplySignatures/ApplyParamTypes. A use is applied only when the size of
// the enum equals the size of what it replaces (component length, parameter length, or the existing data length when
// data is defined); parameter counts never change; a function must still have the expected name.
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.SourceType;

public class ApplyEnums extends GhidraScript {
    private static final CategoryPath STRUCTS = new CategoryPath("/NovaLite");
    private static final CategoryPath ENUMS = new CategoryPath("/NovaLite/enums");

    private static List<Map<String, String>> readCsv(File file) throws IOException {
        String s = Files.readString(file.toPath(), StandardCharsets.UTF_8);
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

    private static File[] list(File dir, String prefix) {
        File[] fs = dir.listFiles((d, n) -> n.startsWith(prefix) && n.endsWith(".csv"));
        if (fs == null) return new File[0];
        Arrays.sort(fs);
        return fs;
    }

    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        File dir = new File(a[0]);
        DataTypeManager dtm = currentProgram.getDataTypeManager();
        // 1. Enum definitions.
        Map<String, EnumDataType> defs = new LinkedHashMap<>();
        int badEnum = 0;
        for (File f : list(dir, "enums_r")) {
            for (Map<String, String> r : readCsv(f)) {
                String name = r.get("enum");
                int size = Integer.parseInt(r.get("size"));
                EnumDataType e = defs.computeIfAbsent(name, k -> new EnumDataType(ENUMS, k, size, dtm));
                if (e.getLength() != size) { badEnum++; continue; }
                String vn = r.get("name");
                long v = Long.decode(r.get("value"));
                try { if (!e.contains(vn)) e.add(vn, v); } catch (IllegalArgumentException ex) { badEnum++; }
            }
        }
        Map<String, DataType> enums = new HashMap<>();
        for (Map.Entry<String, EnumDataType> e : defs.entrySet())
            enums.put(e.getKey(), dtm.addDataType(e.getValue(), DataTypeConflictHandler.REPLACE_HANDLER));
        // 2. Uses.
        int applied = 0, same = 0, noEnum = 0, noTarget = 0, sizeDiff = 0, mismatch = 0, failed = 0;
        try (PrintWriter w = new PrintWriter(new File(a[1]), "UTF-8")) {
            w.println("kind,target,index,enum,result");
            for (File f : list(dir, "enum_uses_r")) {
                for (Map<String, String> r : readCsv(f)) {
                    String kind = r.get("kind"), target = r.get("target"), index = r.getOrDefault("index", ""), en = r.get("enum");
                    String key = kind + "," + target + "," + index + "," + en;
                    DataType et = enums.get(en);
                    if (et == null) { noEnum++; w.println(key + ",no_enum"); continue; }
                    try {
                        if (kind.equals("field")) {
                            DataType sdt = dtm.getDataType(STRUCTS, target);
                            if (!(sdt instanceof Structure)) { noTarget++; w.println(key + ",no_struct"); continue; }
                            Structure s = (Structure) sdt;
                            int off = Integer.decode(index);
                            DataTypeComponent c = s.getComponentAt(off);
                            if (c == null || c.getOffset() != off) { noTarget++; w.println(key + ",no_field"); continue; }
                            if (c.getLength() != et.getLength()) { sizeDiff++; w.println(key + ",size_differs"); continue; }
                            if (c.getDataType().isEquivalent(et)) { same++; w.println(key + ",same"); continue; }
                            s.replaceAtOffset(off, et, et.getLength(), c.getFieldName(), c.getComment());
                        } else if (kind.equals("param")) {
                            String[] t = target.split(":", 2);
                            Function fn = getFunctionAt(toAddr(Long.decode(t[0])));
                            if (fn == null) { noTarget++; w.println(key + ",missing"); continue; }
                            if (t.length > 1 && !fn.getName().equals(t[1])) { mismatch++; w.println(key + ",name_mismatch(" + fn.getName() + ")"); continue; }
                            int idx = Integer.parseInt(index);
                            if (idx < 1 || idx > fn.getParameterCount()) { noTarget++; w.println(key + ",no_param"); continue; }
                            Parameter p = fn.getParameter(idx - 1);
                            if (p.getLength() != et.getLength()) { sizeDiff++; w.println(key + ",size_differs"); continue; }
                            if (p.getDataType().isEquivalent(et)) { same++; w.println(key + ",same"); continue; }
                            if (fn.getSignatureSource() == SourceType.DEFAULT) fn.setSignatureSource(SourceType.USER_DEFINED);
                            p.setDataType(et, SourceType.USER_DEFINED);
                        } else if (kind.equals("global")) {
                            Address at = toAddr(Long.decode(target));
                            Data d = getDataAt(at);
                            if (d != null && d.isDefined()) {
                                if (d.getLength() != et.getLength()) { sizeDiff++; w.println(key + ",size_differs"); continue; }
                                if (d.getDataType().isEquivalent(et)) { same++; w.println(key + ",same"); continue; }
                            }
                            clearListing(at, at.add(et.getLength() - 1));
                            createData(at, et);
                        } else { noTarget++; w.println(key + ",bad_kind"); continue; }
                        applied++; w.println(key + ",applied");
                    } catch (Exception ex) {
                        failed++; w.println(key + ",failed(" + ex.getClass().getSimpleName() + ")");
                    }
                }
            }
        }
        println("ApplyEnums: enums=" + enums.size() + " bad_enum_rows=" + badEnum + " applied=" + applied + " same=" + same
            + " no_enum=" + noEnum + " no_target=" + noTarget + " size_differs=" + sizeDiff + " mismatch=" + mismatch + " failed=" + failed);
    }
}
