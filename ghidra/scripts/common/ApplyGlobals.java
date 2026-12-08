// @category NovaLite
// -postScript ApplyGlobals.java <globals.csv> <structs.csv|naming-dir|-> <high|medium|low> <report.csv>
// Names and types RAM globals from offline proposals (naming/globals_r1.csv, structs_r1.csv).
// globals.csv: addr,new_name,type,confidence,category,evidence. type: u8 u16 u32 s8 s16 s32 ptr code_ptr
// struct:<Name> array:<u8|u16|u32>:<n> or empty (label only). structs.csv: struct,offset,field,type,evidence
// (structure types in category /NovaLite; a field with an empty type is named as undefinedN, N from "extent=0xN"
// in its evidence, default 1). A label is not placed over a user-defined one; a type is applied
// only over undefined bytes or data the analysis created with a default/undefined type, never over
// instructions or other typed data.
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;

public class ApplyGlobals extends GhidraScript {
    private static final CategoryPath CAT = new CategoryPath("/NovaLite");
    private final Map<String, DataType> structs = new HashMap<>();
    private DataTypeManager dtm;

    private static List<Map<String, String>> readCsv(String path) throws IOException {
        String s = Files.readString(new File(path).toPath(), StandardCharsets.UTF_8);
        if (s.startsWith("\uFEFF")) s = s.substring(1);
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

    private DataType type(String t) {
        if (t == null || t.isEmpty()) return null;
        switch (t) {
            case "u8": return UnsignedCharDataType.dataType;
            case "u16": return UnsignedShortDataType.dataType;
            case "u32": return UnsignedIntegerDataType.dataType;
            case "s8": return SignedCharDataType.dataType;
            case "s16": return ShortDataType.dataType;
            case "s32": return IntegerDataType.dataType;
            case "ptr": return new PointerDataType(VoidDataType.dataType, 4, dtm);
            case "code_ptr": {
                FunctionDefinitionDataType fn = new FunctionDefinitionDataType(CAT, "code_fn", dtm);
                return new PointerDataType(dtm.addDataType(fn, DataTypeConflictHandler.KEEP_HANDLER), 4, dtm);
            }
        }
        if (t.startsWith("struct:")) {
            DataType s = structs.get(t.substring(7));
            if (s == null) throw new IllegalArgumentException("Undefined struct " + t);
            return s;
        }
        if (t.startsWith("array:")) {
            String[] p = t.split(":");
            DataType el = type(p[1]);
            int n = Integer.decode(p[2]);
            return new ArrayDataType(el, n, el.getLength(), dtm);
        }
        throw new IllegalArgumentException("Unknown type " + t);
    }

    private static final java.util.regex.Pattern EXTENT = java.util.regex.Pattern.compile("extent=0x([0-9A-Fa-f]+)");

    // A field without a type (mixed-width accesses) is named but left undefined, sized by "extent=0xN" in its evidence.
    private DataType fieldType(Map<String, String> f) {
        DataType dt = type(f.get("type"));
        if (dt != null) return dt;
        java.util.regex.Matcher m = EXTENT.matcher(f.getOrDefault("evidence", ""));
        int n = m.find() ? Integer.parseInt(m.group(1), 16) : 1;
        return Undefined.getUndefinedDataType(n);
    }

    private void buildStructs(String path) throws Exception {
        Map<String, List<Map<String, String>>> byName = new LinkedHashMap<>();
        for (Map<String, String> r : readCsv(path)) byName.computeIfAbsent(r.get("struct"), k -> new ArrayList<>()).add(r);
        for (Map.Entry<String, List<Map<String, String>>> e : byName.entrySet()) {
            int size = 0;
            for (Map<String, String> f : e.getValue()) size = Math.max(size, Integer.decode(f.get("offset")) + fieldType(f).getLength());
            StructureDataType s = new StructureDataType(CAT, e.getKey(), size, dtm);
            for (Map<String, String> f : e.getValue()) {
                if (f.get("field").startsWith("pad_")) continue;
                DataType dt = fieldType(f);
                s.replaceAtOffset(Integer.decode(f.get("offset")), dt, dt.getLength(), f.get("field"), null);
            }
            structs.put(e.getKey(), dtm.addDataType(s, DataTypeConflictHandler.REPLACE_HANDLER));
        }
    }

    // True when the new type puts a pointer of the same length at this offset (the analysis created pointer data
    // where a structure has a pointer member, e.g. a5_reassembly.buffer).
    private static boolean pointerKept(DataType newType, int off, Data old) {
        if (!(old.getDataType() instanceof Pointer)) return false;
        if (newType instanceof Pointer) return off == 0 && newType.getLength() == old.getLength();
        if (newType instanceof Structure) {
            DataTypeComponent c = ((Structure) newType).getComponentAt(off);
            return c != null && c.getOffset() == off && c.getDataType() instanceof Pointer && c.getLength() == old.getLength();
        }
        return false;
    }

    // Only bytes that are undefined, data whose type is undefined/default (created by reference analysis), or
    // pointer data that the new type keeps as a pointer at the same offset.
    private boolean clearable(Address start, Address end, DataType newType) {
        Listing l = currentProgram.getListing();
        if (l.getInstructions(new AddressSet(start, end), true).hasNext()) return false;
        Data d = l.getDefinedDataContaining(start);
        DataIterator it = l.getDefinedData(new AddressSet(start, end), true);
        List<Data> all = new ArrayList<>();
        if (d != null) all.add(d);
        while (it.hasNext()) all.add(it.next());
        for (Data x : all) {
            DataType t = x.getDataType();
            if (t instanceof Undefined || t instanceof DefaultDataType) continue;
            if (x.getAddress().compareTo(start) >= 0 && pointerKept(newType, (int) x.getAddress().subtract(start), x)) continue;
            return false;
        }
        return true;
    }

    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        dtm = currentProgram.getDataTypeManager();
        // A structure file, or a directory whose structs_r*.csv are all loaded in name order (later rounds may
        // use earlier structures), or "-". A directory avoids list separators, which cmd.exe would interpret.
        File sf = new File(a[1]);
        if (sf.isDirectory()) {
            File[] fs = sf.listFiles((d, n) -> n.startsWith("structs_r") && n.endsWith(".csv"));
            Arrays.sort(fs);
            for (File x : fs) buildStructs(x.getPath());
        } else if (!a[1].equals("-") && sf.exists()) buildStructs(a[1]);
        int minimum = rank(a[2]);
        SymbolTable st = currentProgram.getSymbolTable();
        Listing listing = currentProgram.getListing();
        int labels = 0, typed = 0, skipped = 0;
        try (PrintWriter w = new PrintWriter(new File(a[3]), "UTF-8")) {
            w.println("addr,name,type,result");
            for (Map<String, String> r : readCsv(a[0])) {
                if (rank(r.getOrDefault("confidence", "")) < minimum) continue;
                Address at = toAddr(Long.decode(r.get("addr")));
                String name = r.get("new_name"), t = r.getOrDefault("type", "");
                if (!currentProgram.getMemory().contains(at)) { skipped++; w.println(at + "," + name + "," + t + ",outside_memory"); continue; }
                String res;
                Symbol prim = st.getPrimarySymbol(at);
                if (prim != null && prim.getSource() != SourceType.DEFAULT && !prim.getName().equals(name)
                        && !prim.getName().startsWith("DAT_")) {
                    res = "label_protected(" + prim.getName() + ")";
                } else {
                    Symbol s = st.getGlobalSymbol(name, at);
                    if (s == null) s = st.createLabel(at, name, SourceType.USER_DEFINED);
                    if (!s.isPrimary()) s.setPrimary();
                    labels++;
                    res = "label";
                }
                DataType dt = type(t);
                if (dt != null) {
                    Address end = at.add(dt.getLength() - 1);
                    Data cur = listing.getDataAt(at);
                    if (cur != null && cur.getDataType().isEquivalent(dt)) res += ";type_same";
                    else if (!currentProgram.getMemory().contains(at, end) || !clearable(at, end, dt)) res += ";type_conflict";
                    else { clearListing(at, end); createData(at, dt); typed++; res += ";typed"; }
                }
                w.println(at + "," + name + "," + t + "," + res);
            }
        }
        println("ApplyGlobals: structs=" + structs.size() + " labels=" + labels + " typed=" + typed + " skipped=" + skipped);
    }
}
