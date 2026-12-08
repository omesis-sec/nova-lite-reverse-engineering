// @category NovaLite
// -postScript FixLostFlows.java <report.csv>
// Direct calls and jumps whose flow reference was deleted along the pipeline: the instruction still says where it goes,
// so the pseudo-C is right, but callers, function bodies and reachability are not. Puts the reference back. Idempotent.
import java.io.*;
import java.util.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;
public class FixLostFlows extends GhidraScript {
    @Override public void run() throws Exception {
        ReferenceManager rm = currentProgram.getReferenceManager();
        int n = 0;
        try (PrintWriter w = new PrintWriter(new File(getScriptArgs()[0]), "UTF-8")) {
            w.println("addr,function,target,target_function,type");
            InstructionIterator it = currentProgram.getListing().getInstructions(true);
            while (it.hasNext()) {
                Instruction i = it.next();
                Address[] d = i.getDefaultFlows();
                if (d == null || d.length == 0) continue;
                Set<Address> have = new HashSet<>(Arrays.asList(i.getFlows()));
                FlowType ft = i.getFlowType();
                for (Address t : d) {
                    if (have.contains(t) || !t.isMemoryAddress()) continue;
                    RefType rt = ft.isCall() ? (ft.isConditional() ? RefType.CONDITIONAL_CALL : RefType.UNCONDITIONAL_CALL)
                        : (ft.isConditional() ? RefType.CONDITIONAL_JUMP : RefType.UNCONDITIONAL_JUMP);
                    rm.addMemoryReference(i.getAddress(), t, rt, SourceType.DEFAULT, Reference.MNEMONIC);
                    if (!Arrays.asList(i.getFlows()).contains(t)) throw new IllegalStateException("no flow at " + i.getAddress());
                    Function f = getFunctionContaining(i.getAddress()), g = getFunctionAt(t);
                    w.println(i.getAddress() + "," + (f == null ? "" : f.getName()) + "," + t + "," + (g == null ? "" : g.getName()) + "," + rt);
                    n++;
                }
            }
        }
        println("FixLostFlows: restored=" + n);
    }
}
