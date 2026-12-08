// @category NovaLite
// -postScript ApplyCallFacts.java <call_facts_r*.csv>: addr,name,return_type,convention,evidence.
// return_type (a C name, empty = keep): for functions whose result the decompiler does not recognize by itself.
// convention (empty = keep): __keepr1 = the function never writes r1 and callers rely on it.
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.Function;
import ghidra.program.model.symbol.SourceType;

public class ApplyCallFacts extends GhidraScript {
    private DataType type(String s) {
        switch (s) {
            case "int": return IntegerDataType.dataType;
            case "uint": return UnsignedIntegerDataType.dataType;
            case "ushort": return UnsignedShortDataType.dataType;
            case "uchar": return UnsignedCharDataType.dataType;
            case "float": return FloatDataType.dataType;
            case "double": return DoubleDataType.dataType;
            case "void": return VoidDataType.dataType;
            case "ulonglong": return UnsignedLongLongDataType.dataType;
            case "void *": return new PointerDataType(VoidDataType.dataType, currentProgram.getDataTypeManager());
            default: throw new IllegalArgumentException("type " + s);
        }
    }

    @Override public void run() throws Exception {
        int ret = 0, conv = 0, bad = 0;
        for (String line : Files.readAllLines(Path.of(getScriptArgs()[0]), StandardCharsets.UTF_8)) {
            String[] c = line.split(",", 5);
            if (c.length < 4 || !c[0].startsWith("0x")) continue;
            Function f = getFunctionAt(toAddr(Long.decode(c[0])));
            if (f == null || !f.getName().equals(c[1])) { println("mismatch: " + c[0] + " " + c[1] + " " + f); bad++; continue; }
            if (!c[3].isEmpty() && !c[3].equals(f.getCallingConventionName())) { f.setCallingConvention(c[3]); conv++; }
            if (!c[2].isEmpty() && !f.getReturnType().isEquivalent(type(c[2]))) { f.setReturnType(type(c[2]), SourceType.USER_DEFINED); ret++; }
        }
        println("ApplyCallFacts: returns=" + ret + " conventions=" + conv + " mismatch=" + bad);
    }
}
