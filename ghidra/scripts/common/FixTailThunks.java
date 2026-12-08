// @category NovaLite
// -postScript FixTailThunks.java <report.csv>
// A plain "goto" from one function to the entry of another is a tail call. Left as a jump, the decompiler prints the
// whole target again inside the caller: a 2-byte thunk came out as a copy of a 1.5 KB function. Marks it CALL_RETURN, so
// it reads "target(...); return;". Ghidra thunks become ordinary functions for that. Idempotent.
import java.io.*;
import java.util.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
public class FixTailThunks extends GhidraScript {
    @Override public void run() throws Exception {
        FunctionManager fm = currentProgram.getFunctionManager();
        int jumps = 0, thunks = 0;
        try (PrintWriter w = new PrintWriter(new File(getScriptArgs()[0]), "UTF-8")) {
            w.println("addr,function,target,target_function,was_thunk");
            InstructionIterator it = currentProgram.getListing().getInstructions(true);
            while (it.hasNext()) {
                Instruction i = it.next();
                if (i.getFlowOverride() != FlowOverride.NONE) continue;
                FlowType ft = i.getFlowType();
                if (!ft.isJump() || !ft.isUnConditional() || ft.isComputed() || i.getFlows().length != 1) continue;
                Function f = fm.getFunctionContaining(i.getAddress()), g = fm.getFunctionAt(i.getFlows()[0]);
                if (f == null || g == null || f.equals(g)) continue;
                boolean thunk = f.isThunk();
                if (thunk) {
                    String name = f.getSymbol().getSource() == SourceType.DEFAULT ? g.getName() + "_thunk" : f.getName();
                    f.setThunkedFunction(null);
                    f.setName(name, SourceType.USER_DEFINED);
                    thunks++;
                }
                i.setFlowOverride(FlowOverride.CALL_RETURN);
                jumps++;
                w.println(i.getAddress() + "," + f.getName() + "," + g.getEntryPoint() + "," + g.getName() + "," + thunk);
            }
        }
        println("FixTailThunks: jumps=" + jumps + " thunks=" + thunks);
    }
}
