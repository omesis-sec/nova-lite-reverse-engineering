// @category NovaLite
// -postScript ApplyFieldPointers.java <struct_ptr_fields.csv> <report.csv>
// Gives typed targets to pointer fields of the /NovaLite structures (naming/struct_ptr_fields_r*.csv, made by
// build_struct_ptr_fields.py from the SDK debug layouts; columns struct,offset,field,target,evidence;
// target = struct:<name> or u8/s8/u16/s16/u32/s32). Runs after the last ApplyGlobals, which (re)creates the
// structures with every pointer field as void *. A field is changed only when the structure has a 4-byte pointer
// component at that offset with the same field name; size and offsets never change.
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.data.*;

public class ApplyFieldPointers extends GhidraScript {
    private static final CategoryPath CAT = new CategoryPath("/NovaLite");

    private DataType basic(String t) {
        switch (t) {
            case "u8": return ByteDataType.dataType;
            case "s8": return SignedByteDataType.dataType;
            case "u16": return UnsignedShortDataType.dataType;
            case "s16": return ShortDataType.dataType;
            case "u32": return UnsignedIntegerDataType.dataType;
            case "s32": return IntegerDataType.dataType;
            default: return null;
        }
    }

    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        DataTypeManager dtm = currentProgram.getDataTypeManager();
        int applied = 0, same = 0, noStruct = 0, noField = 0, noTarget = 0, failed = 0;
        List<String> lines = Files.readAllLines(new File(a[0]).toPath(), StandardCharsets.UTF_8);
        try (PrintWriter w = new PrintWriter(new File(a[1]), "UTF-8")) {
            w.println("struct,offset,field,target,result");
            for (int i = 1; i < lines.size(); i++) {
                String line = lines.get(i);
                if (line.isBlank()) continue;
                String[] c = line.split(",", 5);
                String sname = c[0], field = c[2], target = c[3];
                int off = Integer.decode(c[1]);
                String key = sname + "," + c[1] + "," + field + "," + target;
                DataType sdt = dtm.getDataType(CAT, sname);
                if (!(sdt instanceof Structure)) { noStruct++; w.println(key + ",no_struct"); continue; }
                Structure s = (Structure) sdt;
                DataTypeComponent comp = s.getComponentAt(off);
                if (comp == null || comp.getOffset() != off || comp.getLength() != 4 || !(comp.getDataType() instanceof Pointer)
                        || !field.equals(comp.getFieldName())) {
                    noField++; w.println(key + ",no_field"); continue;
                }
                DataType tdt = target.startsWith("struct:") ? dtm.getDataType(CAT, target.substring(7)) : basic(target);
                if (tdt == null || (target.startsWith("struct:") && !(tdt instanceof Structure))) {
                    noTarget++; w.println(key + ",no_target"); continue;
                }
                DataType ptr = new PointerDataType(tdt, 4, dtm);
                if (comp.getDataType().isEquivalent(ptr)) { same++; w.println(key + ",same"); continue; }
                try {
                    s.replaceAtOffset(off, ptr, 4, field, comp.getComment());
                    applied++; w.println(key + ",applied");
                } catch (Exception e) {
                    failed++; w.println(key + ",failed(" + e.getClass().getSimpleName() + ")");
                }
            }
        }
        println("ApplyFieldPointers: applied=" + applied + " same=" + same + " no_struct=" + noStruct + " no_field=" + noField
            + " no_target=" + noTarget + " failed=" + failed);
    }
}
