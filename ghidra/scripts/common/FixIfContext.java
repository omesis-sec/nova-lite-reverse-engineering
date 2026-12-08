// @category Ctrl
// -postScript FixIfContext.java <report.csv>
// pi32v2 "if (...) { }" blocks are decoded through context (ifblock/thenbranch/elsebranch). Where data or a discarded
// decode once sat just before real code, that context stayed behind: the instruction looks conditional ("in_cres") though
// no block opens before it. The reverse also happens: a block body decoded first through a branch lacks the context and
// runs unconditionally. Recomputes the context every block should have from its opener and re-decodes what differs.
import java.io.*;
import java.math.BigInteger;
import java.util.*;
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.lang.Register;
import ghidra.program.model.listing.*;

public class FixIfContext extends GhidraScript {
    private int val(Register r, Address a) {
        BigInteger v = currentProgram.getProgramContext().getValue(r, a, false);
        return v == null ? 0 : v.intValue();
    }
    @Override public void run() throws Exception {
        ProgramContext pc = currentProgram.getProgramContext();
        Register ib = pc.getRegister("ifblock"), cb = pc.getRegister("closebracket"), tb = pc.getRegister("thenbranch"), eb = pc.getRegister("elsebranch");
        Listing l = currentProgram.getListing();
        AddressSet skip = new AddressSet();
        Map<Address, int[]> want = new TreeMap<>();     // ifblock, closebracket, then, else
        InstructionIterator it = l.getInstructions(true);
        int openers = 0;
        while (it.hasNext()) {
            Instruction o = it.next();
            if (o.getLength() != 4 || !o.toString().trim().matches("if[fs]? ?[(].*[{]")) continue;
            openers++;
            // bits 30-31 of the instruction: then-count minus one; bits 28-29: else-count (pi32v2_gen.sinc)
            int top = getByte(o.getAddress().add(3)) & 0xff, t = (top >> 6) + 1, e = (top >> 4) & 3;
            Address a = o.getMaxAddress().add(1);
            // parallel pairs ("_" first half) count as one: the module's own context is right there
            boolean pair = false;
            Address q = a;
            for (int k = 0; k < t + e; k++) {
                Instruction i = l.getInstructionAt(q);
                if (i == null) break;
                if (i.toString().contains("_")) pair = true;
                q = i.getMaxAddress().add(1);
            }
            if (pair) { skip.add(a, q); continue; }
            for (int k = 0; k < t + e; k++) {
                Instruction i = l.getInstructionAt(a);
                if (i == null) break;
                boolean then = k < t;
                want.put(a, new int[] { 1, k == t && e > 0 ? 1 : 0, then ? t - k : 0, then ? e : e - (k - t) });
                a = i.getMaxAddress().add(1);
            }
        }
        Map<Address, int[]> todo = new TreeMap<>();
        it = l.getInstructions(true);
        while (it.hasNext()) {
            Instruction i = it.next();
            int[] w = want.getOrDefault(i.getAddress(), new int[] { 0, 0, 0, 0 });
            int have = val(ib, i.getAddress());
            boolean same = have == w[0] && (have == 0 ? val(cb, i.getAddress()) == 0
                : val(tb, i.getAddress()) == w[2] && val(eb, i.getAddress()) == w[3] && val(cb, i.getAddress()) == w[1]);
            if (!same && !skip.contains(i.getAddress())) todo.put(i.getAddress(), w);
        }
        int done = 0;
        Set<Function> touched = new LinkedHashSet<>();
        try (PrintWriter p = new PrintWriter(new File(getScriptArgs()[0]), "UTF-8")) {
            p.println("addr,had,want,function,insn,insn_after");
            for (Map.Entry<Address, int[]> x : todo.entrySet()) {
                Address at = x.getKey(); int[] w = x.getValue();
                Instruction i = l.getInstructionAt(at);
                Function f = getFunctionContaining(at);
                String had = val(ib, at) + "/" + val(cb, at) + "/" + val(tb, at) + "/" + val(eb, at), before = i.toString();
                Address max = i.getMaxAddress();
                FlowOverride fo = i.getFlowOverride();
                l.clearCodeUnits(at, max, false);
                pc.setValue(ib, at, at, BigInteger.valueOf(w[0]));
                pc.setValue(cb, at, at, BigInteger.valueOf(w[1]));
                pc.setValue(tb, at, at, BigInteger.valueOf(w[2]));
                pc.setValue(eb, at, at, BigInteger.valueOf(w[3]));
                new DisassembleCommand(at, new AddressSet(at, max), false).applyTo(currentProgram, monitor);
                Instruction n = l.getInstructionAt(at);
                if (n != null && fo != FlowOverride.NONE) n.setFlowOverride(fo);
                p.println(at + "," + had + "," + w[0] + "/" + w[1] + "/" + w[2] + "/" + w[3] + "," + (f == null ? "" : f.getName()) + ",\"" + before + "\",\"" + n + "\"");
                if (n == null) throw new IllegalStateException("lost instruction at " + at + " (" + before + ")");
                done++;
                if (f != null) touched.add(f);
            }
            for (Function f : touched) ghidra.app.cmd.function.CreateFunctionCmd.fixupFunctionBody(currentProgram, f, monitor);
        }
        println("FixIfContext: openers=" + openers + " fixed=" + done);
    }
}
