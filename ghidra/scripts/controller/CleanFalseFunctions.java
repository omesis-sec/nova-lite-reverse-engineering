// @category Ctrl
// -postScript CleanFalseFunctions.java <zoneStart> <zoneEnd> <report.csv> [global] [forceAddr ...]
// global: run ONLY the global rule (after a clean re-disassembly): remove default-named functions outside the zone whose
// current flow reaches a non-instruction address and whose entry has no reference of any kind from other code.
// Removes functions whose entry lies in a data zone and that are not reached by flow (call/jump)
// references from code outside the zone. Data-referenced zone functions are removed too when they
// contain bad-instruction bookmarks (tables decoded as code). forceAddr entries are always removed.
// Their instructions are cleared so the bytes become undefined data again.
import java.io.*;
import java.util.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;

public class CleanFalseFunctions extends GhidraScript {
    private boolean inZone(Address a, long lo, long hi) {
        long v = a.getOffset();
        return a.getAddressSpace().equals(currentProgram.getAddressFactory().getDefaultAddressSpace()) && v >= lo && v < hi;
    }

    private boolean hasBadBookmark(Function f) {
        BookmarkManager bm = currentProgram.getBookmarkManager();
        // Bad-instruction bookmarks sit at or just past the function's last decoded byte.
        AddressSet span = new AddressSet(f.getBody());
        Address after = f.getBody().getMaxAddress().next();
        if (after != null) span.add(after, after.add(7));
        for (Address p : span.getAddresses(true)) {
            for (Bookmark b : bm.getBookmarks(p, BookmarkType.ERROR)) {
                String c = b.getCategory() + " " + b.getComment();
                if (c.contains("Bad Instruction") || c.contains("Unable to resolve constructor") || c.contains("bad instruction")) return true;
            }
        }
        return false;
    }

    // Any reference (flow or data) to the entry from outside the function itself.
    private boolean referencedByOther(Function f, ReferenceManager rm, FunctionManager fm) {
        Listing l = currentProgram.getListing();
        for (Reference r : rm.getReferencesTo(f.getEntryPoint())) {
            Address from = r.getFromAddress();
            Function src = fm.getFunctionContaining(from);
            if (src != null && src.equals(f)) continue;            // self reference
            // Only references made by real code or by defined data count; leftovers from
            // instructions that were cleared (now undefined bytes) do not.
            if (l.getInstructionContaining(from) != null || l.getDefinedDataContaining(from) != null) return true;
            if (r.getSource() == SourceType.USER_DEFINED) return true;
        }
        return false;
    }

    // First address reached by fall-through or a direct flow that has no instruction start
    // while lying in initialized executable memory (decoded data or an offcut target).
    private Address flowIntoNothing(Function f) {
        Listing l = currentProgram.getListing();
        AddressSetView exec = currentProgram.getMemory().getExecuteSet();
        InstructionIterator it = l.getInstructions(f.getBody(), true);
        while (it.hasNext()) {
            Instruction ins = it.next();
            java.util.List<Address> targets = new java.util.ArrayList<>(java.util.Arrays.asList(ins.getFlows()));
            if (ins.getFallThrough() != null) targets.add(ins.getFallThrough());
            for (Address t : targets) {
                if (!exec.contains(t) || !currentProgram.getMemory().getBlock(t).isInitialized()) continue;
                if (l.getInstructionAt(t) == null) return t;
            }
        }
        return null;
    }

    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        if (a.length < 3) throw new IllegalArgumentException("args: <zoneStart> <zoneEnd> <report.csv> [forceAddr...]");
        long lo = Long.decode(a[0]), hi = Long.decode(a[1]);
        Set<Long> force = new HashSet<>();
        boolean global = false;
        for (int i = 3; i < a.length; i++) {
            if (a[i].equals("global")) global = true; else force.add(Long.decode(a[i]));
        }
        FunctionManager fm = currentProgram.getFunctionManager();
        ReferenceManager rm = currentProgram.getReferenceManager();
        Listing listing = currentProgram.getListing();

        Set<Function> reached = new HashSet<>();
        Set<Function> dataRefd = new HashSet<>();
        Deque<Function> work = new ArrayDeque<>();
        for (Function f : fm.getFunctions(true)) {
            if (!inZone(f.getEntryPoint(), lo, hi)) work.add(f);
        }
        Set<Function> visited = new HashSet<>(work);
        while (!work.isEmpty()) {
            monitor.checkCancelled();
            Function f = work.poll();
            for (Address src : f.getBody().getAddresses(true)) {
                for (Reference r : rm.getReferencesFrom(src)) {
                    Function t = fm.getFunctionContaining(r.getToAddress());
                    if (t == null || !inZone(t.getEntryPoint(), lo, hi)) continue;
                    if (r.getReferenceType().isFlow()) {
                        reached.add(t);
                        if (visited.add(t)) work.add(t);
                    } else {
                        dataRefd.add(t);
                    }
                }
            }
        }
        int kept = 0, totalRemoved = 0, cleared = 0, round = 0;
        try (PrintWriter w = new PrintWriter(new File(a[2]), "UTF-8")) {
          w.println("addr,name,size,decision,reason");
          while (true) {
            round++;
            List<Function> remove = new ArrayList<>();
            for (Function f : fm.getFunctions(true)) {
                Address e = f.getEntryPoint();
                boolean forced = force.contains(e.getOffset());
                if (global) {
                    // Global mode only: decided on the current (clean) listing, never on old bookmarks.
                    if (inZone(e, lo, hi) || f.getSymbol().getSource() != SourceType.DEFAULT) continue;
                    // Stubs in byte-less memory (ROM, RAM reservations) cannot be judged from their bytes.
                    ghidra.program.model.mem.MemoryBlock blk = currentProgram.getMemory().getBlock(e);
                    if (blk == null || !blk.isInitialized()) continue;
                    // A pi32v2 "push {rets, ...}" prologue (0x0410, 0x0474..0x047f) marks a real function.
                    int h0 = (getByte(e) & 0xff) | ((getByte(e.add(1)) & 0xff) << 8);
                    if (h0 == 0x0410 || (h0 >= 0x0474 && h0 <= 0x047f)) continue;
                    Address bad = flowIntoNothing(f);
                    if (bad == null || referencedByOther(f, rm, fm)) continue;
                    w.println(String.format("0x%08X,%s,%d,remove,global: flow into non-instruction at %s and no reference from other code",
                        e.getOffset(), f.getName(), f.getBody().getNumAddresses(), bad));
                    remove.add(f);
                    continue;
                }
                boolean selfOnly = false;
                if (!forced && !inZone(e, lo, hi)) continue;
                String decision, reason;
                if (forced) { decision = "remove"; reason = "forced (data table referenced by index)"; }
                else if (selfOnly) { decision = "remove"; reason = "global: bad instructions and no flow reference from another function"; }
                else if (reached.contains(f)) { decision = "keep"; reason = "flow-reachable from code outside zone"; }
                else if (dataRefd.contains(f) && !hasBadBookmark(f)) { decision = "keep"; reason = "data-referenced (possible callback), no bad instructions"; }
                else { decision = "remove"; reason = dataRefd.contains(f) ? "data-referenced but contains bad instructions" : "unreachable"; }
                w.println(String.format("0x%08X,%s,%d,%s,%s", e.getOffset(), f.getName(), f.getBody().getNumAddresses(), decision, reason));
                if (decision.equals("remove")) remove.add(f); else kept++;
            }
            for (Function f : remove) {
            AddressSetView body = new AddressSet(f.getBody());
            Address e = f.getEntryPoint();
            fm.removeFunction(e);
            // only clear instructions not owned by another (kept) function
            for (AddressRange r : body) {
                for (Address p = r.getMinAddress(); p != null && p.compareTo(r.getMaxAddress()) <= 0; ) {
                    Instruction ins = listing.getInstructionAt(p);
                    Address next = ins == null ? p.next() : ins.getMaxAddress().next();
                    if (ins != null && fm.getFunctionContaining(p) == null) {
                        listing.clearCodeUnits(ins.getMinAddress(), ins.getMaxAddress(), false);
                        cleared++;
                    }
                    p = next;
                }
            }
            currentProgram.getBookmarkManager().setBookmark(e, BookmarkType.ANALYSIS, "CleanFalseFunctions",
                "False function removed (data decoded as code)");
            }
            totalRemoved += remove.size();
            // Zone mode is a single decision pass; global mode repeats, because clearing one false
            // function can leave its neighbours flowing into nothing.
            if (!global || remove.isEmpty() || round >= 20) break;
          }
        }
        // keep analysis from re-creating them: disassembly will not restart without references
        println("CleanFalseFunctions: removed=" + totalRemoved + " rounds=" + round + " kept=" + kept + " instructionsCleared=" + cleared);
    }
}
