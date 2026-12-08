// @category Ctrl
// -postScript FixRepContext.java <report.csv> <dry|fix>
// pi32v2 rep blocks mark their end address through globalset(reploop/replen). Disassembly at false
// starts (seeding of data) leaves stale reploop=1 at random addresses, so real instructions decoded
// there later get a spurious "loop back" conditional jump. This keeps reploop only where a decoded rep
// instruction really ends its body, clears it elsewhere and re-disassembles the affected instructions.
import java.io.*;
import java.math.BigInteger;
import java.util.*;
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.lang.Register;
import ghidra.program.model.listing.*;

public class FixRepContext extends GhidraScript {
    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        boolean fix = a.length > 1 && a[1].equals("fix");
        ProgramContext pc = currentProgram.getProgramContext();
        Register reploop = pc.getRegister("reploop");
        if (reploop == null) throw new IllegalStateException("reploop context register not found");
        Listing listing = currentProgram.getListing();
        Set<Address> validEnds = new HashSet<>();
        InstructionIterator it = listing.getInstructions(true);
        int reps = 0;
        while (it.hasNext()) {
            Instruction ins = it.next();
            if (!ins.getMnemonicString().startsWith("rep")) continue;
            reps++;
            int h = (getByte(ins.getAddress()) & 0xff) | ((getByte(ins.getAddress().add(1)) & 0xff) << 8);
            int r = (h >> 4) & 0xf;
            validEnds.add(ins.getAddress().add(2 + (r * 2 + 2)));
        }
        List<Address> stale = new ArrayList<>();
        AddressSetView exec = currentProgram.getMemory().getExecuteSet();
        for (AddressRange rg : pc.getRegisterValueAddressRanges(reploop)) {
            BigInteger v = pc.getValue(reploop, rg.getMinAddress(), false);
            if (v == null || v.signum() == 0) continue;
            for (Address p : new AddressSet(rg).getAddresses(true)) {
                if (!validEnds.contains(p)) stale.add(p);
            }
        }
        int redone = 0;
        try (PrintWriter w = new PrintWriter(new File(a[0]), "UTF-8")) {
            w.println("addr,instruction,function");
            for (Address p : stale) {
                Instruction ins = listing.getInstructionAt(p);
                Function f = getFunctionContaining(p);
                w.println(String.format("%s,\"%s\",%s", p, ins == null ? "" : ins.toString().replace("\"", "'"), f == null ? "" : f.getName()));
                if (!fix) continue;
                pc.setValue(reploop, p, p, BigInteger.ZERO);
                if (ins != null) {
                    listing.clearCodeUnits(p, ins.getMaxAddress(), false);
                    DisassembleCommand cmd = new DisassembleCommand(p, null, true);
                    cmd.applyTo(currentProgram, monitor);
                    redone++;
                }
            }
        }
        println("FixRepContext: reps=" + reps + " validEnds=" + validEnds.size() + " staleAddresses=" + stale.size() +
            " redisassembled=" + redone + " mode=" + (fix ? "fix" : "dry"));
    }
}
