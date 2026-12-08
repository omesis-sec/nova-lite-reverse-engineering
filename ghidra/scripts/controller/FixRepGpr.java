// @category Ctrl
// -postScript FixRepGpr.java <report.csv>
// "rep n rX { ... }" leaves rX = 0 when the loop ends (module-patch/jieli-module-fixes.patch). Programs disassembled before
// that patch lack the repgv/repgpr context at the end of the body. This sets it where it matters: where the compiler
// tests rX right after the body and jumps back to the rep (without it the decompiler sees an endless loop).
import java.io.*;
import java.math.BigInteger;
import java.util.*;
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.lang.Register;
import ghidra.program.model.listing.*;

public class FixRepGpr extends GhidraScript {
    @Override public void run() throws Exception {
        ProgramContext pc = currentProgram.getProgramContext();
        Register gv = pc.getRegister("repgv"), gpr = pc.getRegister("repgpr");
        if (gv == null || gpr == null) throw new IllegalStateException("module without pi32v2_repgpr.py");
        Listing l = currentProgram.getListing();
        List<Address[]> todo = new ArrayList<>();
        int idiom = 0;
        InstructionIterator it = l.getInstructions(true);
        while (it.hasNext()) {
            Instruction ins = it.next();
            if (!ins.getMnemonicString().startsWith("rep") || ins.getLength() != 2) continue;
            Address at = ins.getAddress();
            int h = (getByte(at) & 0xff) | ((getByte(at.add(1)) & 0xff) << 8);
            if ((h & 0xff00) != 0x0300) continue;
            Address end = at.add(2 + ((h >> 4) & 0xf) * 2 + 2);
            Instruction e = l.getInstructionAt(end);
            if (e == null || !Arrays.asList(e.getFlows()).contains(at)) continue;
            idiom++;
            BigInteger v = pc.getValue(gv, end, false);
            if (v == null || v.signum() == 0) todo.add(new Address[] { at, end });
        }
        int done = 0;
        try (PrintWriter w = new PrintWriter(new File(getScriptArgs()[0]), "UTF-8")) {
            w.println("rep,end,before,after,function");
            for (Address[] x : todo) {
                Instruction e = l.getInstructionAt(x[1]);
                String before = e.toString();
                Address max = e.getMaxAddress();
                l.clearCodeUnits(x[1], max, false);
                pc.setValue(gv, x[1], x[1], BigInteger.ONE);
                pc.setValue(gpr, x[1], x[1], BigInteger.valueOf(getByte(x[0]) & 0xf));
                new DisassembleCommand(x[1], new AddressSet(x[1], max), false).applyTo(currentProgram, monitor);
                Instruction n = l.getInstructionAt(x[1]);
                if (n == null || !n.toString().equals(before)) throw new IllegalStateException("changed at " + x[1] + ": " + before + " -> " + n);
                done++;
                Function f = getFunctionContaining(x[1]);
                w.println(x[0] + "," + x[1] + ",\"" + before + "\",\"" + n + "\"," + (f == null ? "" : f.getName()));
            }
        }
        println("FixRepGpr: idiom=" + idiom + " fixed=" + done);
    }
}
