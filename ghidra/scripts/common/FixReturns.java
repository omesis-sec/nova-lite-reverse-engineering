// @category NovaLite
// -postScript FixReturns.java <report.csv>: functions the decompiler gives a 64-bit result only because r1 is live at the
// return (return CONCAT44(...), undefined8). The result becomes 32-bit; void when no caller uses it; 64-bit again when a
// caller reads r1 after the call. Functions with a prototype, and the real 64-bit and double arithmetic, stay as they are.
import java.io.PrintWriter;
import java.util.*;
import ghidra.app.decompiler.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.data.*;
import ghidra.program.model.lang.Register;
import ghidra.program.model.listing.*;
import ghidra.program.model.pcode.*;
import ghidra.program.model.symbol.SourceType;

public class FixReturns extends GhidraScript {
    private DecompInterface di;

    private HighFunction high(Function f) {
        di.flushCache();
        DecompileResults r = di.decompileFunction(f, 60, monitor);
        return r == null ? null : r.getHighFunction();
    }

    private static boolean open(Function f) {
        DataType t = f.getReturnType();
        return t == DataType.DEFAULT || t.getName().equals("undefined");
    }

    @Override public void run() throws Exception {
        di = new DecompInterface();
        di.openProgram(currentProgram);
        Map<Address, Function> cand = new LinkedHashMap<>();
        for (Function f : currentProgram.getFunctionManager().getFunctions(true)) {
            if (f.isThunk() || f.isExternal() || !open(f) || getInstructionAt(f.getEntryPoint()) == null) continue;
            if (f.getName().matches(".*(64|double|longlong|_word_pair|_pair$).*") || f.getEntryPoint().getOffset() == 0x01E047F4L) continue;
            HighFunction h = high(f);
            if (h != null && h.getFunctionPrototype().getReturnType() != null && h.getFunctionPrototype().getReturnType().getLength() == 8) cand.put(f.getEntryPoint(), f);
        }
        for (Function f : cand.values()) f.setReturnType(Undefined4DataType.dataType, SourceType.ANALYSIS);
        Set<Function> callers = new LinkedHashSet<>();
        Set<Address> called = new HashSet<>(), used = new HashSet<>(), wide = new HashSet<>();
        for (Function f : cand.values()) callers.addAll(f.getCallingFunctions(monitor));
        Register r1 = currentProgram.getRegister("r1");
        for (Function c : callers) {
            HighFunction h = c.isThunk() ? null : high(c);
            if (h == null) {   // unknown use
                for (Function f : c.getCalledFunctions(monitor)) { called.add(f.getEntryPoint()); used.add(f.getEntryPoint()); }
                continue;
            }
            Map<Address, Address> at = new HashMap<>();   // call instruction -> candidate
            List<PcodeOpAST> ops = new ArrayList<>();
            Iterator<PcodeOpAST> it = h.getPcodeOps();
            while (it.hasNext()) ops.add(it.next());
            for (PcodeOpAST op : ops) {
                if (op.getOpcode() != PcodeOp.CALL || !cand.containsKey(op.getInput(0).getAddress())) continue;
                Address f = op.getInput(0).getAddress();
                at.put(op.getSeqnum().getTarget(), f);
                called.add(f);
                if (op.getOutput() != null && op.getOutput().getDescendants().hasNext()) used.add(f);
            }
            for (PcodeOpAST op : ops) {
                Varnode o = op.getOutput();
                if (op.getOpcode() != PcodeOp.INDIRECT || o == null || !o.isRegister() || !op.getInput(0).isConstant() || !o.getDescendants().hasNext()) continue;
                Address f = at.get(op.getSeqnum().getTarget());
                if (f != null && o.getOffset() >= r1.getOffset() && o.getOffset() < r1.getOffset() + 4) wide.add(f);
            }
        }
        di.dispose();
        int n4 = 0, n0 = 0, n8 = 0;
        try (PrintWriter w = new PrintWriter(getScriptArgs()[0], "UTF-8")) {
            w.println("addr,function,result");
            for (Function f : cand.values()) {
                Address a = f.getEntryPoint();
                String res;
                if (wide.contains(a)) { f.setReturnType(DataType.DEFAULT, SourceType.DEFAULT); n8++; res = "64-bit"; }
                else if (called.contains(a) && !used.contains(a)) { f.setReturnType(VoidDataType.dataType, SourceType.ANALYSIS); n0++; res = "void"; }
                else { n4++; res = "32-bit"; }
                w.println("0x" + a + "," + f.getName() + "," + res);
            }
        }
        println("FixReturns: 32-bit=" + n4 + " void=" + n0 + " kept_64-bit=" + n8);
    }
}
