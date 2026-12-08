// @category NovaLite
// -postScript FixRomTailCalls.java <romStart> <romEnd>
// Unconditional jumps from code into a byte-less ROM range are tail calls: mark them CALL_RETURN
// so the decompiler emits a call instead of following flow into memory without bytes.
// Jumps that start inside the range are left alone: if the ROM has bytes, its own loops stay loops.
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;

public class FixRomTailCalls extends GhidraScript {
    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        long lo = Long.decode(a[0]), hi = Long.decode(a[1]);
        int fixed = 0, conditional = 0;
        InstructionIterator it = currentProgram.getListing().getInstructions(true);
        while (it.hasNext()) {
            monitor.checkCancelled();
            Instruction ins = it.next();
            FlowType ft = ins.getFlowType();
            if (!ft.isJump() || ft.isComputed()) continue;
            long src = ins.getAddress().getOffset();
            if (src >= lo && src < hi) continue;
            for (Address t : ins.getFlows()) {
                long v = t.getOffset();
                if (v < lo || v >= hi) continue;
                if (ft.isConditional()) { conditional++; println("conditional jump to ROM at " + ins.getAddress()); continue; }
                ins.setFlowOverride(FlowOverride.CALL_RETURN);
                fixed++;
            }
        }
        println("FixRomTailCalls: fixed=" + fixed + " conditional_left=" + conditional);
    }
}
