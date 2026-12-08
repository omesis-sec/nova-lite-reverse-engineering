// @category Dongle
// -postScript RepairFlowConflicts.java <report.csv>
// Seeding can create a function a few bytes into an instruction that real code later flows into
// (e.g. 0x01E068E0 inside the 6-byte instruction at 0x01E068DE). The real flow then hits undefined
// bytes, because disassembling there would overlap the false function's first instruction.
// For every flow target (fall-through or direct jump) that is undefined and not inside an instruction:
// if disassembly there fails and the next instruction start within 8 bytes is the entry of a
// default-named function that no other code references, that function is removed, its instructions
// are cleared and the target is disassembled again. A stray instruction there that no function owns and
// nothing references is cleared the same way (and restored if the target still does not decode). Repeats to a fixpoint; bodies of the functions
// that own the repaired flow are recomputed.
import java.io.*;
import java.util.*;
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.cmd.function.CreateFunctionCmd;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.symbol.*;

public class RepairFlowConflicts extends GhidraScript {
    private boolean referencedByOtherCode(Function f) {
        Listing l = currentProgram.getListing();
        for (Reference r : currentProgram.getReferenceManager().getReferencesTo(f.getEntryPoint())) {
            Address from = r.getFromAddress();
            if (f.getBody().contains(from)) continue;
            if (l.getInstructionContaining(from) != null || l.getDefinedDataContaining(from) != null) return true;
        }
        return false;
    }

    private boolean referencedByCode(Address a) {
        Listing l = currentProgram.getListing();
        for (Reference r : currentProgram.getReferenceManager().getReferencesTo(a))
            if (l.getInstructionContaining(r.getFromAddress()) != null || l.getDefinedDataContaining(r.getFromAddress()) != null) return true;
        return false;
    }

    @Override public void run() throws Exception {
        Listing l = currentProgram.getListing();
        FunctionManager fm = currentProgram.getFunctionManager();
        AddressSet init = new AddressSet();
        for (MemoryBlock b : currentProgram.getMemory().getBlocks())
            if (b.isInitialized() && b.isExecute()) init.add(b.getStart(), b.getEnd());
        int repaired = 0, rounds = 0;
        Set<Function> owners = new HashSet<>();
        try (PrintWriter w = new PrintWriter(new File(getScriptArgs()[0]), "UTF-8")) {
            w.println("target,from,removed_function,removed_size,result");
            boolean changed = true;
            while (changed && rounds++ < 10) {
                changed = false;
                List<Address[]> work = new ArrayList<>();
                InstructionIterator it = l.getInstructions(true);
                while (it.hasNext()) {
                    Instruction ins = it.next();
                    List<Address> ts = new ArrayList<>(Arrays.asList(ins.getFlows()));
                    if (ins.getFallThrough() != null && !ins.getFlowType().isTerminal()) ts.add(ins.getFallThrough());
                    for (Address t : ts)
                        if (init.contains(t) && l.getInstructionContaining(t) == null) work.add(new Address[] {t, ins.getAddress()});
                }
                for (Address[] p : work) {
                    Address t = p[0];
                    if (l.getInstructionContaining(t) != null) continue;   // fixed by an earlier repair
                    new DisassembleCommand(t, null, true).applyTo(currentProgram, monitor);
                    if (l.getInstructionAt(t) != null) {                   // plain missing code
                        w.println(t + "," + p[1] + ",,,disassembled");
                        changed = true;
                        Function o = fm.getFunctionContaining(p[1]); if (o != null) owners.add(o);
                        continue;
                    }
                    Instruction next = l.getInstructionAfter(t);
                    if (next == null || next.getAddress().subtract(t) >= 8) continue;
                    // A stray instruction owned by no function and referenced by nothing (left over from a removed
                    // false function) can block the real one too (0x01E063A8 inside the 4-byte branch at 0x01E063A6).
                    if (fm.getFunctionContaining(next.getAddress()) == null && !referencedByCode(next.getAddress())) {
                        Address na = next.getAddress();
                        String desc = next.toString();
                        l.clearCodeUnits(next.getMinAddress(), next.getMaxAddress(), false);
                        new DisassembleCommand(t, null, true).applyTo(currentProgram, monitor);
                        boolean ok = l.getInstructionAt(t) != null;
                        w.println(t + "," + p[1] + ",stray " + na + " " + desc.replace(',', ';') + ",0," + (ok ? "repaired" : "still_undecodable"));
                        if (ok) { repaired++; changed = true; Function o = fm.getFunctionContaining(p[1]); if (o != null) owners.add(o); }
                        else new DisassembleCommand(na, null, true).applyTo(currentProgram, monitor);   // put it back
                        continue;
                    }
                    Function bad = fm.getFunctionAt(next.getAddress());
                    if (bad == null || bad.getSymbol().getSource() != SourceType.DEFAULT || referencedByOtherCode(bad)) continue;
                    AddressSet body = new AddressSet(bad.getBody());
                    long size = body.getNumAddresses();
                    String name = bad.getName();
                    fm.removeFunction(bad.getEntryPoint());
                    for (AddressRange r : body) {
                        for (Address a = r.getMinAddress(); a != null && a.compareTo(r.getMaxAddress()) <= 0; ) {
                            Instruction i = l.getInstructionAt(a);
                            Address nx = i == null ? a.next() : i.getMaxAddress().next();
                            if (i != null && fm.getFunctionContaining(a) == null) l.clearCodeUnits(i.getMinAddress(), i.getMaxAddress(), false);
                            a = nx;
                        }
                    }
                    new DisassembleCommand(t, null, true).applyTo(currentProgram, monitor);
                    boolean ok = l.getInstructionAt(t) != null;
                    w.println(t + "," + p[1] + "," + name + "," + size + "," + (ok ? "repaired" : "still_undecodable"));
                    if (ok) { repaired++; changed = true; Function o = fm.getFunctionContaining(p[1]); if (o != null) owners.add(o); }
                }
            }
        }
        for (Function o : owners) if (!o.isDeleted()) CreateFunctionCmd.fixupFunctionBody(currentProgram, o, monitor);
        println("RepairFlowConflicts: repaired=" + repaired + " rounds=" + rounds + " ownersFixed=" + owners.size());
    }
}
