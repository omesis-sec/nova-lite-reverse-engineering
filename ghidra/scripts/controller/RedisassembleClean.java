// @category Ctrl
// -postScript RedisassembleClean.java <report.txt>
// Removes stale pi32v2 rep context left by disassembly at false starts: clears every instruction in
// initialized executable memory, zeroes the reploop/replen context, re-disassembles from the entry
// points of the surviving functions only, then recomputes function bodies.
import java.io.*;
import java.math.BigInteger;
import java.util.*;
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.cmd.function.CreateFunctionCmd;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.lang.Register;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.MemoryBlock;

public class RedisassembleClean extends GhidraScript {
    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        Listing listing = currentProgram.getListing();
        ProgramContext pc = currentProgram.getProgramContext();
        AddressSet exec = new AddressSet();
        for (MemoryBlock b : currentProgram.getMemory().getBlocks())
            if (b.isExecute() && b.isInitialized()) exec.add(b.getStart(), b.getEnd());
        AddressSet entries = new AddressSet();
        List<Function> funcs = new ArrayList<>();
        for (Function f : currentProgram.getFunctionManager().getFunctions(true)) {
            if (exec.contains(f.getEntryPoint())) { entries.add(f.getEntryPoint()); funcs.add(f); }
        }
        long before = listing.getNumInstructions();
        AddressSet code = new AddressSet();
        InstructionIterator it = listing.getInstructions(exec, true);
        while (it.hasNext()) { Instruction i = it.next(); code.add(i.getMinAddress(), i.getMaxAddress()); }
        for (AddressRange r : code) { monitor.checkCancelled(); listing.clearCodeUnits(r.getMinAddress(), r.getMaxAddress(), false); }
        int zeroed = 0;
        for (String name : new String[] {"reploop", "replen"}) {
            Register reg = pc.getRegister(name);
            if (reg == null) continue;
            for (AddressRange r : exec) { pc.setValue(reg, r.getMinAddress(), r.getMaxAddress(), BigInteger.ZERO); zeroed++; }
        }
        DisassembleCommand cmd = new DisassembleCommand(entries, null, true);
        cmd.applyTo(currentProgram, monitor);
        long after = listing.getNumInstructions();
        int fixed = 0;
        for (Function f : funcs) {
            monitor.checkCancelled();
            if (CreateFunctionCmd.fixupFunctionBody(currentProgram, f, monitor)) fixed++;
        }
        String msg = "RedisassembleClean: entries=" + entries.getNumAddresses() + " instructionsBefore=" + before +
            " instructionsAfter=" + after + " contextRangesZeroed=" + zeroed + " bodiesFixed=" + fixed;
        try (PrintWriter w = new PrintWriter(new File(a[0]), "UTF-8")) { w.println(msg); }
        println(msg);
    }
}
