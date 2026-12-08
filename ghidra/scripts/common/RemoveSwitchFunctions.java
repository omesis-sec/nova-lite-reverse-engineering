// @category NovaLite
// -postScript RemoveSwitchFunctions.java <report.csv>
// Stage A's auto-analysis can create a function whose entry is the tbb/tbh switch instruction itself
// (named "switchD", no callers), cutting the real function in two. Removes every function whose entry
// instruction is tbb/tbh and that has no call reference, then recomputes the bodies of the functions
// that reach the switch (by fall-through or by a jump), so the switch returns to its real owner. When
// nothing reaches the unowned code before the switch, that code is the start of a function that was never
// created: the entry is moved there.
import java.io.*;
import java.util.*;
import ghidra.app.cmd.function.CreateFunctionCmd;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;

public class RemoveSwitchFunctions extends GhidraScript {
    private static boolean isTable(Instruction i) {
        if (i == null) return false;
        String t = i.toString().trim().toLowerCase(Locale.ROOT);
        return t.startsWith("tbb") || t.startsWith("tbh");
    }

    @Override public void run() throws Exception {
        Listing l = currentProgram.getListing();
        FunctionManager fm = currentProgram.getFunctionManager();
        ReferenceManager rm = currentProgram.getReferenceManager();
        List<Function> victims = new ArrayList<>();
        for (Function f : fm.getFunctions(true)) {
            if (!isTable(l.getInstructionAt(f.getEntryPoint()))) continue;
            if (f.getSymbol().getSource() == SourceType.USER_DEFINED && !f.getName().startsWith("switchD")) continue;
            boolean called = false;
            for (Reference r : rm.getReferencesTo(f.getEntryPoint()))
                if (r.getReferenceType().isCall()) { called = true; break; }
            if (!called) victims.add(f);
        }
        int removed = 0;
        Set<Function> owners = new LinkedHashSet<>();
        try (PrintWriter w = new PrintWriter(new File(getScriptArgs()[0]), "UTF-8")) {
            w.println("entry,name,size,owners");
            for (Function f : victims) {
                Address e = f.getEntryPoint();
                Set<Function> mine = new LinkedHashSet<>();
                // Walk back over the fall-through run of instructions that no function owns (the guard and
                // the code before it often end up unowned); every flow into that run, and the function the
                // run falls out of, identifies the real owner.
                // Start at the beginning of the body block that holds the switch: a task loop
                // (pend; if (r0 != 0xd) goto head; switch (msg)) puts the loop head before the table.
                Address cur = f.getBody().getRangeContaining(e).getMinAddress();
                List<Address> run = new ArrayList<>();
                run.add(cur);
                for (int steps = 0; steps < 64; steps++) {
                    Instruction before = l.getInstructionBefore(cur);
                    if (before == null || !cur.equals(before.getFallThrough())) break;
                    Function o = fm.getFunctionContaining(before.getAddress());
                    if (o != null) { if (!o.equals(f)) mine.add(o); break; }
                    cur = before.getAddress();
                    run.add(cur);
                }
                for (Address x : run)
                    for (Reference r : rm.getReferencesTo(x)) {
                        Function o = fm.getFunctionContaining(r.getFromAddress());
                        if (r.getReferenceType().isFlow() && o != null && !o.equals(f)) mine.add(o);
                    }
                if (mine.isEmpty()) {
                    // Nothing reaches the unowned run: its first instruction is the real entry of a function that
                    // was never created (e.g. 0x01E214AA "[--sp] = {rets, r7-r4}" right after the previous return).
                    // Move the function's entry there.
                    Address start = run.get(run.size() - 1);
                    if (start.equals(e)) { w.println(e + "," + f.getName() + "," + f.getBody().getNumAddresses() + ",kept: no owner reaches it"); continue; }
                    long size = f.getBody().getNumAddresses();
                    String name = f.getName();
                    fm.removeFunction(e);
                    Function nf = createFunction(start, null);
                    w.println(e + "," + name + "," + size + ",entry moved to " + start + (nf == null ? " (FAILED)" : " size=" + nf.getBody().getNumAddresses()));
                    if (nf != null) removed++;
                    continue;
                }
                StringBuilder sb = new StringBuilder();
                for (Function o : mine) sb.append(o.getEntryPoint()).append(' ').append(o.getName()).append(';');
                w.println(e + "," + f.getName() + "," + f.getBody().getNumAddresses() + "," + sb);
                fm.removeFunction(e);
                removed++;
                owners.addAll(mine);
            }
        }
        for (Function o : owners) if (!o.isDeleted()) CreateFunctionCmd.fixupFunctionBody(currentProgram, o, monitor);
        println("RemoveSwitchFunctions: removed=" + removed + " ownersFixed=" + owners.size());
    }
}
