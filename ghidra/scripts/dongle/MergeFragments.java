// @category Dongle
// -postScript MergeFragments.java <report.csv> <entry> [<entry> ...] [force:<addr> ...]
// force:<addr> removes that fragment function first even if it has CALL references (a goto into a
// function entry is recorded as a call), so the flow from the entry continues through it.
// clear:<addr> removes the default-named function at addr and clears its instructions (offcut decode);
// disasm:<addr> then disassembles from addr. Both run before force: and the merge.
// Rebuilds functions that seeding split into fragments: from each true entry, follows intra-procedural
// flow (jumps, fall-through and resolved switch references; calls are not followed), removes default-named
// functions whose entry lies on that flow and has no CALL reference, creates the function at the true
// entry and recomputes its body.
import java.io.*;
import java.util.*;
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.cmd.function.CreateFunctionCmd;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;

public class MergeFragments extends GhidraScript {
    private AddressSet flowFrom(Address entry) {
        Listing l = currentProgram.getListing();
        ReferenceManager rm = currentProgram.getReferenceManager();
        AddressSet seen = new AddressSet();
        Deque<Address> work = new ArrayDeque<>();
        work.add(entry);
        while (!work.isEmpty()) {
            Address a = work.poll();
            if (seen.contains(a)) continue;
            Instruction ins = l.getInstructionAt(a);
            if (ins == null) continue;
            seen.add(ins.getMinAddress(), ins.getMaxAddress());
            FlowType ft = ins.getFlowType();
            if (ins.getFallThrough() != null && !ft.isTerminal()) work.add(ins.getFallThrough());
            if (ft.isJump()) {
                for (Address t : ins.getFlows()) work.add(t);
                // switch overrides are stored as references
                for (Reference r : rm.getReferencesFrom(a)) if (r.getReferenceType().isJump()) work.add(r.getToAddress());
            }
        }
        return seen;
    }

    private boolean hasCallRef(Address e) {
        for (Reference r : currentProgram.getReferenceManager().getReferencesTo(e))
            if (r.getReferenceType().isCall()) return true;
        return false;
    }

    @Override public void run() throws Exception {
        String[] raw = getScriptArgs();
        FunctionManager fm = currentProgram.getFunctionManager();
        List<String> args = new ArrayList<>();
        Set<Address> forced = new HashSet<>();
        List<Address> clears = new ArrayList<>(), disasms = new ArrayList<>();
        for (String x : raw) {
            if (x.startsWith("force:")) forced.add(toAddr(Long.decode(x.substring(6))));
            else if (x.startsWith("clear:")) clears.add(toAddr(Long.decode(x.substring(6))));
            else if (x.startsWith("disasm:")) disasms.add(toAddr(Long.decode(x.substring(7))));
            else args.add(x);
        }
        String[] a = args.toArray(new String[0]);
        Listing listing = currentProgram.getListing();
        for (Address ca : clears) {
            Function cf = fm.getFunctionAt(ca);
            AddressSet body = cf == null ? new AddressSet(ca, ca) : new AddressSet(cf.getBody());
            if (cf != null && cf.getSymbol().getSource() == SourceType.DEFAULT) fm.removeFunction(ca);
            for (AddressRange r : body) {
                Instruction first = listing.getInstructionContaining(r.getMinAddress());
                Address lo = first == null ? r.getMinAddress() : first.getMinAddress();
                Instruction last = listing.getInstructionContaining(r.getMaxAddress());
                Address hi = last == null ? r.getMaxAddress() : last.getMaxAddress();
                listing.clearCodeUnits(lo, hi, false);
            }
            println("MergeFragments: cleared " + ca + " (" + body.getNumAddresses() + " bytes)");
        }
        for (Address da : disasms) {
            new DisassembleCommand(da, null, true).applyTo(currentProgram, monitor);
            println("MergeFragments: disassembled from " + da + " -> " + (listing.getInstructionAt(da) != null));
        }
        for (Address fa : forced) {
            Function ff = fm.getFunctionAt(fa);
            if (ff != null && ff.getSymbol().getSource() == SourceType.DEFAULT) {
                fm.removeFunction(fa);
                // calls recorded on gotos into the old entry become plain jumps again
                for (Reference r : currentProgram.getReferenceManager().getReferencesTo(fa)) {
                    Instruction src = currentProgram.getListing().getInstructionAt(r.getFromAddress());
                    if (src != null && src.getFlowOverride() != FlowOverride.NONE && !src.getPrototype().getFlowType(src.getInstructionContext()).isCall())
                        src.setFlowOverride(FlowOverride.NONE);
                }
                println("MergeFragments: forced removal of " + fa);
            }
        }
        try (PrintWriter w = new PrintWriter(new File(a[0]), "UTF-8")) {
            w.println("entry,removed_fragment,fragment_size,body_size_after");
            for (int i = 1; i < a.length; i++) {
                Address entry = toAddr(Long.decode(a[i]));
                if (currentProgram.getListing().getInstructionAt(entry) == null) {
                    Function stub = fm.getFunctionAt(entry);
                    if (stub != null && stub.getBody().getNumAddresses() <= 1) fm.removeFunction(entry);
                    new DisassembleCommand(entry, null, true).applyTo(currentProgram, monitor);
                }
                AddressSet flow = flowFrom(entry);
                List<Function> frags = new ArrayList<>();
                for (Function f : fm.getFunctions(flow, true)) {
                    Address e = f.getEntryPoint();
                    if (e.equals(entry) || !flow.contains(e)) continue;
                    if (f.getSymbol().getSource() != SourceType.DEFAULT || (hasCallRef(e) && !forced.contains(e))) continue;
                    frags.add(f);
                }
                List<String> rows = new ArrayList<>();
                for (Function f : frags) {
                    rows.add(f.getName() + "," + f.getBody().getNumAddresses());
                    fm.removeFunction(f.getEntryPoint());
                }
                Function main = fm.getFunctionAt(entry);
                if (main == null) {
                    CreateFunctionCmd cmd = new CreateFunctionCmd(entry);
                    if (!cmd.applyTo(currentProgram, monitor)) throw new IllegalStateException("create failed at " + entry + ": " + cmd.getStatusMsg());
                    main = fm.getFunctionAt(entry);
                } else {
                    CreateFunctionCmd.fixupFunctionBody(currentProgram, main, monitor);
                }
                long size = main.getBody().getNumAddresses();
                if (rows.isEmpty()) w.println(entry + ",,," + size);
                for (String r : rows) w.println(entry + "," + r + "," + size);
                println("MergeFragments: entry=" + entry + " removed=" + frags.size() + " flowBytes=" + flow.getNumAddresses() + " body=" + size);
            }
        }
    }
}
