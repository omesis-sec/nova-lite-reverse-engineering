// @category NovaLite
// -postScript CreateCodeEntries.java <code_entries.csv> <report.csv>
// Creates the functions that only a pointer reaches (interrupt handlers, task entries, callback tables), which call
// following never finds. code_entries.csv: addr,source. An entry is created only where the bytes decode and every flow
// of the new body lands on an instruction; then the direct call targets of the new code get their functions too.
// Nothing is created inside an existing function body or in the middle of an instruction. Idempotent.
import java.io.*;
import java.nio.file.*;
import java.util.*;
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.cmd.function.CreateFunctionCmd;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.*;

public class CreateCodeEntries extends GhidraScript {
    private final Deque<Function> fresh = new ArrayDeque<>();
    private int created;
    private final Set<Address> tried = new HashSet<>();
    private final Map<String, String> reason = new TreeMap<>();
    private Map<Address, String> dissolved = new LinkedHashMap<>();
    private final List<Address> merge = new ArrayList<>();
    private final Set<Address> exclude = new HashSet<>();

    private String make(Address at) throws Exception {
        Listing l = currentProgram.getListing();
        MemoryBlock b = currentProgram.getMemory().getBlock(at);
        if (b == null || !b.isInitialized()) return "no_bytes";
        if (getFunctionAt(at) != null) return "exists";
        if (getFunctionContaining(at) != null) return "inside_" + getFunctionContaining(at).getName();
        Instruction c = l.getInstructionContaining(at);
        if (c != null && !c.getAddress().equals(at)) return "offcut";
        AddressSet added = new AddressSet();
        if (c == null) {
            Data d = l.getDefinedDataContaining(at);
            if (d != null) return "defined_data";
            DisassembleCommand cmd = new DisassembleCommand(at, null, true);
            cmd.applyTo(currentProgram, monitor);
            added.add(cmd.getDisassembledAddressSet());
            if (l.getInstructionAt(at) == null) return "no_code";
        }
        if (!new CreateFunctionCmd(at).applyTo(currentProgram, monitor)) return undo(added, "create_failed");
        Function f = getFunctionAt(at);
        InstructionIterator it = l.getInstructions(f.getBody(), true);
        while (it.hasNext()) {
            Instruction i = it.next();
            List<Address> ts = new ArrayList<>(Arrays.asList(i.getFlows()));
            if (i.getFallThrough() != null) ts.add(i.getFallThrough());
            for (Address t : ts) {
                MemoryBlock tb = currentProgram.getMemory().getBlock(t);
                if (tb != null && tb.isInitialized() && l.getInstructionAt(t) == null && l.getInstructionContaining(t) == null) {
                    DisassembleCommand cmd = new DisassembleCommand(t, null, true);
                    cmd.applyTo(currentProgram, monitor);
                    added.add(cmd.getDisassembledAddressSet());
                }
                if (tb != null && tb.isInitialized() && l.getInstructionAt(t) == null) {
                    currentProgram.getFunctionManager().removeFunction(at);
                    return undo(added, "bad_flow_" + i.getAddress() + "_to_" + t);
                }
            }
        }
        if (!added.isEmpty()) CreateFunctionCmd.fixupFunctionBody(currentProgram, f, monitor);
        created++; fresh.add(f);
        return "created_" + f.getBody().getNumAddresses();
    }
    private String undo(AddressSet added, String why) throws Exception {
        for (AddressRange r : added) currentProgram.getListing().clearCodeUnits(r.getMinAddress(), r.getMaxAddress(), false);
        return why;
    }
    // functions whose code falls or jumps into at
    private Set<Function> sources(Address at) {
        Set<Function> r = new LinkedHashSet<>();
        Instruction p = currentProgram.getListing().getInstructionBefore(at);
        if (p != null && at.equals(p.getFallThrough()) && getFunctionContaining(p.getAddress()) != null) r.add(getFunctionContaining(p.getAddress()));
        for (ghidra.program.model.symbol.Reference q : currentProgram.getReferenceManager().getReferencesTo(at)) {
            Function f = getFunctionContaining(q.getFromAddress());
            if (q.getReferenceType().isJump() && f != null) r.add(f);
        }
        return r;
    }
    // "merge" rows: blocks of another function that became functions of their own (a seed in the middle of an instruction)
    private void dissolve(PrintWriter w) throws Exception {
        FunctionManager fm = currentProgram.getFunctionManager();
        Listing l = currentProgram.getListing();
        Map<Address, String> was = new LinkedHashMap<>();
        for (Address at : merge) {
            Function f = fm.getFunctionAt(at);
            if (f == null) { w.println("0x" + at + ",merge,absent"); continue; }
            was.put(at, f.getName() + "_" + f.getBody().getNumAddresses());
            fm.removeFunction(at);
            for (ghidra.program.model.symbol.Reference q : currentProgram.getReferenceManager().getReferencesTo(at)) {
                Instruction i = l.getInstructionAt(q.getFromAddress());
                if (i != null && i.getFlowOverride() == FlowOverride.CALL_RETURN && i.getPrototype().getFlowType(i.getInstructionContext()).isJump())
                    i.setFlowOverride(FlowOverride.NONE);
            }
        }
        absorb();
        for (Address at : was.keySet()) for (Function o : sources(at)) if (getFunctionContaining(at) == null) CreateFunctionCmd.fixupFunctionBody(currentProgram, o, monitor);
        absorb();
        dissolved = was;
    }
    // functions that flow into decoded code no function owns take it in
    private void absorb() throws Exception {
        Listing l = currentProgram.getListing();
        for (int pass = 0; pass < 12; pass++) {
            Set<Function> fs = new LinkedHashSet<>();
            InstructionIterator it = l.getInstructions(true);
            while (it.hasNext()) {
                Instruction i = it.next();
                Function f = getFunctionContaining(i.getAddress());
                if (f == null) continue;
                List<Address> ts = new ArrayList<>();
                if (i.getFallThrough() != null) ts.add(i.getFallThrough());
                if (i.getFlowType().isJump()) {
                    ts.addAll(Arrays.asList(i.getFlows()));
                    for (ghidra.program.model.symbol.Reference q : i.getReferencesFrom()) if (q.getReferenceType().isJump()) ts.add(q.getToAddress());
                }
                for (Address t : ts) if (l.getInstructionAt(t) != null && getFunctionContaining(t) == null) { fs.add(f); reason.put(f.getName(), i.getAddress() + "->" + t); }
            }
            boolean grew = false;
            for (Function f : fs) {
                long n = f.getBody().getNumAddresses();
                CreateFunctionCmd.fixupFunctionBody(currentProgram, f, monitor);
                grew |= f.getBody().getNumAddresses() != n;
            }
            if (!grew) { if (!fs.isEmpty()) println("absorb: still open " + reason); break; }
            reason.clear();
        }
    }
    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        try (PrintWriter w = new PrintWriter(new File(a[1]), "UTF-8"); BufferedReader r = Files.newBufferedReader(Path.of(a[0]))) {
            w.println("addr,source,status");
            String line = r.readLine();
            while ((line = r.readLine()) != null) {
                if (line.isBlank()) continue;
                String[] c = line.split(",", -1);
                if (c[1].equals("remove")) {   // a function that starts inside a real instruction
                    Address at = toAddr(Long.decode(c[0]));
                    Function f = getFunctionAt(at);
                    if (f != null) {
                        currentProgram.getFunctionManager().removeFunction(at);
                        Instruction i = currentProgram.getListing().getInstructionAt(at);
                        if (i != null) currentProgram.getListing().clearCodeUnits(at, i.getMaxAddress(), false);
                    }
                    w.println(c[0] + ",remove," + (f == null ? "absent" : "removed_" + f.getName()));
                    continue;
                }
                if (c[1].equals("merge")) { merge.add(toAddr(Long.decode(c[0]))); continue; }
                if (c[1].equals("clear")) {    // misaligned decode no function owns, up to the next function or gap
                    Address at = toAddr(Long.decode(c[0]));
                    long n = 0;
                    for (Instruction i; (i = currentProgram.getListing().getInstructionAt(at)) != null && getFunctionContaining(at) == null; n += i.getLength()) {
                        Address next = i.getMaxAddress().add(1);
                        currentProgram.getListing().clearCodeUnits(at, i.getMaxAddress(), false);
                        at = next;
                    }
                    w.println(c[0] + ",clear," + n);
                    continue;
                }
                if (c[1].equals("flow")) {     // code the previous instruction flows into but never decoded
                    Address at = toAddr(Long.decode(c[0]));
                    Address at0 = at;
                    long n = 0;
                    Listing li = currentProgram.getListing();
                    for (int k = 0; k < 64 && at0 != null && li.getInstructionContaining(at0) == null; k++) {
                        for (int b = 0; b < 6; b++) {    // an instruction is at most 6 bytes long
                        Data d = li.getDefinedDataContaining(at0.add(b));
                        if (d != null) { w.println("0x" + at0 + ",was_data," + d); li.clearCodeUnits(d.getMinAddress(), d.getMaxAddress(), false); }
                        }
                        ghidra.program.model.lang.Register ctx = currentProgram.getLanguage().getContextBaseRegister();
                        if (ctx != null && ctx != ghidra.program.model.lang.Register.NO_CONTEXT)
                            currentProgram.getProgramContext().setRegisterValue(at0, at0, new ghidra.program.model.lang.RegisterValue(ctx, java.math.BigInteger.ZERO));
                        DisassembleCommand cmd = new DisassembleCommand(at0, null, true);
                        cmd.applyTo(currentProgram, monitor);
                        n += cmd.getDisassembledAddressSet().getNumAddresses();
                        // straight on into the next hole, if the run stopped at leftover data
                        Instruction x = li.getInstructionAt(at0);
                        while (x != null && x.getFallThrough() != null && li.getInstructionAt(x.getFallThrough()) != null) x = li.getInstructionAt(x.getFallThrough());
                        at0 = x == null ? null : x.getFallThrough();
                    }
                    w.println(c[0] + ",flow," + n);
                    if (getFunctionAt(at) != null) CreateFunctionCmd.fixupFunctionBody(currentProgram, getFunctionAt(at), monitor);
                    for (Function o : sources(at)) CreateFunctionCmd.fixupFunctionBody(currentProgram, o, monitor);
                    continue;
                }
                if (c[1].equals("exclude")) { exclude.add(toAddr(Long.decode(c[0]))); continue; }
                w.println(c[0] + "," + c[1] + "," + make(toAddr(Long.decode(c[0]))));
            }
            absorb();
            dissolve(w);
            for (Function f : currentProgram.getFunctionManager().getFunctions(true)) fresh.add(f);   // every direct call target
            boolean again = true;
            while (again) {
                while (!fresh.isEmpty()) {
                    Function f = fresh.poll();
                    List<Address> ts = new ArrayList<>();
                    InstructionIterator it = currentProgram.getListing().getInstructions(f.getBody(), true);
                    while (it.hasNext()) { Instruction i = it.next(); if (i.getFlowType().isCall() && !i.getFlowType().isComputed()) ts.addAll(Arrays.asList(i.getFlows())); }
                    for (Address t : ts) { String st = make(t); if (!st.equals("exists") && !st.equals("no_bytes")) w.println("0x" + t + ",call_from_" + f.getName() + "," + st); }
                }
                // decoded code no function owns, right where a function (or a rts) ended: the next one of a callback group
                again = false;
                List<Address> starts = new ArrayList<>();
                InstructionIterator it = currentProgram.getListing().getInstructions(true);
                while (it.hasNext()) {
                    Instruction i = it.next();
                    Address at = i.getAddress();
                    if (getFunctionContaining(at) != null || !tried.add(at) || exclude.contains(at)) { continue; }
                    Instruction prev = i.getPrevious();
                    boolean flowsIn = prev != null && at.equals(prev.getFallThrough());
                    if (flowsIn) { if (exclude.contains(prev.getAddress())) exclude.add(at); else tried.remove(at); continue; }
                    boolean jumped = false, other = false;
                    for (ghidra.program.model.symbol.Reference q : currentProgram.getReferenceManager().getReferencesTo(at)) {
                        if (q.getReferenceType().isConditional() || (q.getReferenceType().isJump() && getFunctionContaining(q.getFromAddress()) != null)) jumped = true; else other = true;
                    }
                    if (!jumped && other) starts.add(at);
                }
                for (Address t : starts) { String st = make(t); w.println("0x" + t + ",orphan," + st); again |= st.startsWith("created"); }
                absorb();
            }
            absorb();
            for (Map.Entry<Address, String> e : dissolved.entrySet()) {
                Function o = getFunctionContaining(e.getKey());
                w.println("0x" + e.getKey() + ",merge," + e.getValue() + "->" + (o == null ? "UNOWNED" : o.getName() + "_" + o.getBody().getNumAddresses()));
            }
        }
        println("CreateCodeEntries: created=" + created);
    }
}
