// @category Dongle
// PostScript, before FixSwitchTables.java. Optional arg: exclusive code-end offset (hex).
import java.util.*;
import ghidra.app.script.GhidraScript;
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.util.PseudoDisassembler;
import ghidra.app.util.PseudoInstruction;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.MemoryBlock;

public class SeedCode extends GhidraScript {
    private static final long BASE = 0x01e00120L;
    private Address base, end;
    private AddressSet imageSet;
    private final Set<Address> attempted = new HashSet<>();
    private int created, decoded, inside, failed, prologues;

    private boolean inImage(Address a) {
        return a != null && a.getAddressSpace().equals(base.getAddressSpace()) &&
            a.compareTo(base) >= 0 && a.compareTo(end) <= 0 && (a.getOffset() & 1) == 0;
    }

    private void seed(Address a) throws Exception {
        if (!inImage(a) || !attempted.add(a)) return;
        Listing listing = currentProgram.getListing();
        Instruction containing = listing.getInstructionContaining(a);
        if (containing != null && !containing.getAddress().equals(a)) { inside++; return; }
        // Never erase existing data or split existing instructions to force a seed.
        if (containing == null && listing.getDefinedDataContaining(a) != null) { failed++; return; }
        if (containing == null) {
            DisassembleCommand cmd = new DisassembleCommand(a, imageSet, true);
            cmd.enableCodeAnalysis(false);
            cmd.applyTo(currentProgram, monitor);
            if (listing.getInstructionAt(a) != null) decoded++;
        }
        if (listing.getInstructionAt(a) == null) { failed++; return; }
        if (currentProgram.getFunctionManager().getFunctionAt(a) == null) {
            Function f = createFunction(a, null);
            if (f != null) created++; else failed++;
        }
    }

    @Override public void run() throws Exception {
        if (!currentProgram.getLanguageID().toString().equals("q32s:LE:32:default"))
            throw new IllegalArgumentException("Expected q32s:LE:32:default");
        base = toAddr(BASE);
        MemoryBlock image = currentProgram.getMemory().getBlock(base);
        if (image == null || !image.isInitialized()) throw new IllegalStateException("Missing app image");
        // The imported image may have been split by SetupDongle; original file size is fixed.
        end = base.add(159480 - 1);
        if (!currentProgram.getMemory().contains(end)) end = image.getEnd();
        long limit = getScriptArgs().length == 0 ? 0x15900L :
            Long.parseLong(getScriptArgs()[0].replaceFirst("(?i)^0x", ""), 16);
        if (limit <= 0 || limit > end.subtract(base) + 1)
            throw new IllegalArgumentException("Code-end offset outside image");
        imageSet = new AddressSet(base, end);
        int before = currentProgram.getFunctionManager().getFunctionCount();
        seed(base);
        List<Address> starts = new ArrayList<>();
        for (long off = 0; off + 1 < limit; off += 2) {
            monitor.checkCancelled();
            Address a = base.add(off);
            if ((currentProgram.getMemory().getShort(a) & 0xfff0) == 0x0170) starts.add(a);
        }
        prologues = starts.size();
        for (Address a : starts) { monitor.checkCancelled(); seed(a); }

        // Decode potential immediate calls independently, including currently unreachable code.
        // Filtering source instruction boundaries avoids interpreting embedded immediates as calls.
        PseudoDisassembler pseudo = new PseudoDisassembler(currentProgram);
        Set<Address> calls = new TreeSet<>();
        for (long off = 0; off + 1 < limit; off += 2) {
            monitor.checkCancelled();
            Address a = base.add(off);
            Instruction owner = currentProgram.getListing().getInstructionContaining(a);
            if (owner != null && !owner.getAddress().equals(a)) continue;
            if (currentProgram.getListing().getDefinedDataContaining(a) != null) continue;
            int h = currentProgram.getMemory().getShort(a) & 0xffff;
            if ((h & 0xf800) != 0x1000 && (h & 0xffc0) != 0xf380 &&
                (h & 0xffc0) != 0xff80) continue;
            try {
                PseudoInstruction p = pseudo.disassemble(a);
                if (p != null && p.getFlowType().isCall() && !p.getFlowType().isComputed())
                    for (Address target : p.getFlows()) if (inImage(target)) calls.add(target);
            } catch (ghidra.program.model.lang.UnknownInstructionException |
                     ghidra.program.model.lang.InsufficientBytesException |
                     ghidra.program.model.lang.UnknownContextException ex) {
                // A candidate halfword is not necessarily a decodable call.
            }
        }
        for (Address a : calls) { monitor.checkCancelled(); seed(a); }
        // Calls exposed by those seeds can reveal further leaf functions.
        boolean changed;
        do {
            changed = false;
            List<Address> more = new ArrayList<>();
            InstructionIterator it = currentProgram.getListing().getInstructions(true);
            while (it.hasNext()) {
                Instruction i = it.next();
                if (i.getFlowType().isCall() && !i.getFlowType().isComputed())
                    for (Address a : i.getFlows()) if (inImage(a) && !attempted.contains(a)) more.add(a);
            }
            for (Address a : more) { monitor.checkCancelled(); calls.add(a); seed(a); changed = true; }
        } while (changed);
        println("SeedCode: before=" + before + " functions=" +
            currentProgram.getFunctionManager().getFunctionCount() + " created=" + created +
            " prologueCandidates=" + prologues + " uniqueCallTargets=" + calls.size() +
            " newlyDisassembled=" + decoded + " insideInstructionSkipped=" + inside +
            " failedOrData=" + failed + " codeEndOffset=0x" + Long.toHexString(limit));
    }
}
