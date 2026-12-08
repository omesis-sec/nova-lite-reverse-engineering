// @category NovaLite
// -postScript ApplySfr.java <sfr_chip_structs.csv> <sfr_chip_instances.csv> <report.csv>
// Applies the peripheral register map of the JieLi SDK header (bd19.h / br23.h, parsed by parse_sfr.py):
// one structure type per JL_*_TypeDef (category /SDK_SFR, every register a 4-byte unsigned int unless the header
// says otherwise) and, at each instance base, the instance label plus the structure as data, so the decompiler
// prints JL_TIMER1.CON instead of DAT_001e0500. An instance whose range overlaps one already applied, or that
// holds instructions, gets per-register labels (JL_X_FIELD) instead. Instances outside memory are skipped.
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.Memory;
import ghidra.program.model.symbol.*;

public class ApplySfr extends GhidraScript {
    private static final CategoryPath CAT = new CategoryPath("/SDK_SFR");

    private static List<Map<String, String>> readCsv(String path) throws IOException {
        List<String> lines = Files.readAllLines(new File(path).toPath(), StandardCharsets.UTF_8);
        List<Map<String, String>> rows = new ArrayList<>();
        if (lines.isEmpty()) return rows;
        String[] head = split(lines.get(0).replace("\uFEFF", ""));
        for (int i = 1; i < lines.size(); i++) {
            if (lines.get(i).isBlank()) continue;
            String[] v = split(lines.get(i));
            Map<String, String> m = new HashMap<>();
            for (int k = 0; k < head.length; k++) m.put(head[k].trim(), k < v.length ? v[k].trim() : "");
            rows.add(m);
        }
        return rows;
    }

    // Plain CSV with optional double-quoted fields (no embedded newlines in these files).
    private static String[] split(String line) {
        List<String> out = new ArrayList<>();
        StringBuilder f = new StringBuilder();
        boolean q = false;
        for (int i = 0; i < line.length(); i++) {
            char c = line.charAt(i);
            if (q) {
                if (c == '"') { if (i + 1 < line.length() && line.charAt(i + 1) == '"') { f.append('"'); i++; } else q = false; }
                else f.append(c);
            } else if (c == '"') q = true;
            else if (c == ',') { out.add(f.toString()); f.setLength(0); }
            else f.append(c);
        }
        out.add(f.toString());
        return out.toArray(new String[0]);
    }

    private static DataType scalar(int size) {
        switch (size) {
            case 1: return UnsignedCharDataType.dataType;
            case 2: return UnsignedShortDataType.dataType;
            case 4: return UnsignedIntegerDataType.dataType;
            default: throw new IllegalArgumentException("Unsupported register size " + size);
        }
    }

    private void label(Address a, String name, boolean primary) throws Exception {
        SymbolTable st = currentProgram.getSymbolTable();
        Symbol s = st.getGlobalSymbol(name, a);
        if (s == null) s = st.createLabel(a, name, SourceType.USER_DEFINED);
        if (primary && !s.isPrimary()) s.setPrimary();
    }

    @Override public void run() throws Exception {
        String[] args = getScriptArgs();
        DataTypeManager dtm = currentProgram.getDataTypeManager();
        Listing listing = currentProgram.getListing();
        Memory mem = currentProgram.getMemory();

        Map<String, List<Map<String, String>>> fields = new LinkedHashMap<>();
        for (Map<String, String> r : readCsv(args[0])) fields.computeIfAbsent(r.get("type"), k -> new ArrayList<>()).add(r);
        List<Map<String, String>> instances = readCsv(args[1]);
        Map<String, Integer> sizes = new HashMap<>();
        for (Map<String, String> r : instances) sizes.merge(r.get("type"), Integer.decode(r.get("size")), Math::max);

        Map<String, DataType> types = new HashMap<>();
        for (Map.Entry<String, List<Map<String, String>>> e : fields.entrySet()) {
            int size = 0;
            for (Map<String, String> f : e.getValue())
                size = Math.max(size, Integer.decode(f.get("offset")) + Integer.decode(f.get("size")) * Integer.decode(f.get("count")));
            size = Math.max(size, sizes.getOrDefault(e.getKey(), 0));
            if (size == 0) continue;
            StructureDataType s = new StructureDataType(CAT, e.getKey(), size, dtm);
            for (Map<String, String> f : e.getValue()) {
                int off = Integer.decode(f.get("offset")), el = Integer.decode(f.get("size")), n = Integer.decode(f.get("count"));
                DataType dt = n == 1 ? scalar(el) : new ArrayDataType(scalar(el), n, el);
                String access = f.getOrDefault("access", "");
                s.replaceAtOffset(off, dt, dt.getLength(), f.get("field"), access.isEmpty() ? null : access);
            }
            types.put(e.getKey(), dtm.addDataType(s, DataTypeConflictHandler.REPLACE_HANDLER));
        }

        instances.sort(Comparator.comparingLong(r -> Long.decode(r.get("base"))));
        AddressSet applied = new AddressSet();
        int asData = 0, asLabels = 0, outside = 0, labels = 0;
        try (PrintWriter w = new PrintWriter(new File(args[2]), "UTF-8")) {
            w.println("instance,type,base,size,result");
            for (Map<String, String> r : instances) {
                String name = r.get("name");
                DataType dt = types.get(r.get("type"));
                Address base = toAddr(Long.decode(r.get("base")));
                int size = dt == null ? Integer.decode(r.get("size")) : dt.getLength();
                if (size <= 0) { w.println(name + "," + r.get("type") + "," + base + ",0,no_fields"); continue; }
                Address end = base.add(size - 1);
                if (!mem.contains(base, end)) { outside++; w.println(name + "," + r.get("type") + "," + base + "," + size + ",outside_memory"); continue; }
                boolean code = listing.getInstructions(new AddressSet(base, end), true).hasNext();
                if (dt != null && !code && !applied.intersects(base, end)) {
                    clearListing(base, end);
                    createData(base, dt);
                    label(base, name, true);
                    applied.add(base, end);
                    asData++;
                    w.println(name + "," + r.get("type") + "," + base + "," + size + ",data");
                    continue;
                }
                // Overlap (e.g. several instances in one register group) or code: one label per register instead.
                label(base, name, !applied.contains(base));
                for (Map<String, String> f : fields.getOrDefault(r.get("type"), List.of())) {
                    if (f.get("field").toUpperCase(Locale.ROOT).startsWith("RESERVED")) continue;
                    int off = Integer.decode(f.get("offset")), el = Integer.decode(f.get("size")), n = Integer.decode(f.get("count"));
                    for (int k = 0; k < n; k++) {
                        Address a = base.add(off + (long)k * el);
                        String ln = name + "_" + f.get("field") + (n == 1 ? "" : "_" + k);
                        label(a, ln, !applied.contains(a));
                        labels++;
                    }
                }
                asLabels++;
                w.println(name + "," + r.get("type") + "," + base + "," + size + "," + (code ? "labels_code_in_range" : "labels_overlap"));
            }
        }
        println("ApplySfr: types=" + types.size() + " instances=" + instances.size() + " data=" + asData +
            " labelled=" + asLabels + " registerLabels=" + labels + " outsideMemory=" + outside);
    }
}
