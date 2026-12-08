// @category NovaLite
// -postScript FixParams.java <naming-dir> <report.csv> <remap.csv> [<dropped_param_names.csv>]
// Infers the parameter lists again, callees before callers. Lists made with the unpatched module came from a calling
// convention that did not order the registers (a function reading only r2 got one parameter, in r2), from r1_r0 pairs read
// as one 8-byte value (r0 and r1 missing) and from variadic log functions with a fixed prototype (phantom parameters).
// First run on a project: every function without an SDK prototype. Later runs (program option NovaLite.paramsRebuilt):
// only the lists with custom storage or that leave a register read on entry (r0..r3) unexplained.
// Old names and types follow their register, except the names in dropped_param_names.csv (addr,name).
// Prototypes in naming-dir/signatures_r*.csv are kept; the ones read from the pseudo-C (source out_*/decomp_all.c) give
// way when they do not explain the body. remap.csv: addr,function,old_index,new_index,register,name.
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import ghidra.app.decompiler.*;
import ghidra.app.script.GhidraScript;
import ghidra.framework.options.Options;
import ghidra.program.model.address.Address;
import ghidra.program.model.data.DataType;
import ghidra.program.model.lang.Register;
import ghidra.program.model.listing.*;
import ghidra.program.model.pcode.*;
import ghidra.program.model.symbol.SourceType;

public class FixParams extends GhidraScript {
    private static class Old { String name; DataType type; Register reg; }
    private DecompInterface di;
    private final Register[] regs = new Register[4];
    private final Map<Address, List<Old>> old = new HashMap<>();
    private final Map<Address, String> oldProto = new HashMap<>();
    private final Map<Address, Integer> before = new HashMap<>();
    private final Set<Address> slow = new HashSet<>();   // decompiled once only, and left as they are
    private final Set<String> dropped = new HashSet<>();

    private HighFunction high(Function f) throws Exception {
        if (slow.contains(f.getEntryPoint())) return null;
        di.flushCache();
        long t = System.currentTimeMillis();
        DecompileResults r = di.decompileFunction(f, 60, monitor);
        if (System.currentTimeMillis() - t > 8000) { slow.add(f.getEntryPoint()); println("slow: " + f.getName() + " " + (System.currentTimeMillis() - t) + " ms"); }
        return r == null ? null : r.getHighFunction();
    }

    // Number of argument registers the body reads on entry that no parameter explains.
    private int unexplained(HighFunction h) {
        int n = 0;
        for (Register reg : regs) {
            boolean bad = false;
            for (int size : new int[] { 1, 2, 4, 8 }) {
                Iterator<VarnodeAST> it = h.getVarnodes(size, reg.getAddress());
                while (it.hasNext()) {
                    VarnodeAST v = it.next();
                    if (v.isInput() && v.getDescendants().hasNext() && !(v.getHigh() instanceof HighParam)) bad = true;
                }
            }
            if (bad) n++;
        }
        return n;
    }

    private void remember(Function f, int u) {
        Address at = f.getEntryPoint();
        if (old.containsKey(at)) return;
        List<Old> l = new ArrayList<>();
        for (Parameter p : f.getParameters()) {
            Old o = new Old();
            o.name = p.getName(); o.type = p.getDataType(); o.reg = p.getRegister();
            l.add(o);
        }
        old.put(at, l);
        oldProto.put(at, f.getSignature().getPrototypeString());
        before.put(at, u);
    }

    // Same 4-byte register (r0..r3), whatever the width; getBaseRegister() would be the r1_r0 pair.
    private static boolean same(Register x, Register y) {
        return x != null && y != null && x.getOffset() / 4 == y.getOffset() / 4 && x.getAddress().getAddressSpace().equals(y.getAddress().getAddressSpace());
    }

    private void clear(Function f) throws Exception {
        f.setCustomVariableStorage(false);
        if (f.hasVarArgs()) f.setVarArgs(false);
        f.replaceParameters(Function.FunctionUpdateType.DYNAMIC_STORAGE_FORMAL_PARAMS, true, SourceType.ANALYSIS);
        f.setSignatureSource(SourceType.DEFAULT);
    }

    private void infer(Function f) throws Exception {
        HighFunction h = high(f);
        if (h == null) return;
        try {
            HighFunctionDBUtil.commitParamsToDatabase(h, true, HighFunctionDBUtil.ReturnCommitOption.NO_COMMIT, SourceType.ANALYSIS);
        } catch (Exception e) {   // an optimized-away parameter has no storage: leave the list to the decompiler
            println("not committed: " + f.getName() + " " + e.getMessage());
            clear(f);
            return;
        }
        // A parameter named after a local variable of the old reading goes back to param_N.
        for (Parameter p : f.getParameters()) if (p.getSource() != SourceType.DEFAULT) p.setName(null, SourceType.DEFAULT);
        Set<String> used = new HashSet<>();
        for (Old o : old.get(f.getEntryPoint())) for (Parameter p : f.getParameters()) {
            if (!same(o.reg, p.getRegister())) continue;
            try {
                if (o.type.getLength() == p.getLength() && !o.type.getName().startsWith("undefined")) p.setDataType(o.type, SourceType.USER_DEFINED);
                if (!o.name.matches("param_\\d+") && used.add(o.name) && !dropped.contains(f.getEntryPoint() + "," + o.name)) p.setName(o.name, SourceType.USER_DEFINED);
            } catch (Exception e) { println("not restored: " + f.getName() + " " + o.name + " " + e.getMessage()); }
        }
        if (f.getSignatureSource() == SourceType.DEFAULT) f.setSignatureSource(SourceType.ANALYSIS);
    }

    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        for (int k = 0; k < 4; k++) regs[k] = currentProgram.getRegister("r" + k);
        Set<Address> hard = new HashSet<>(), soft = new HashSet<>();
        try (DirectoryStream<Path> ds = Files.newDirectoryStream(Path.of(a[0]), "signatures_r*.csv")) {
            for (Path p : ds) for (String line : Files.readAllLines(p, StandardCharsets.UTF_8)) {
                int c = line.indexOf(',');
                if (c > 2 && line.startsWith("0x")) (line.contains(",out_ctrl/decomp") || line.contains(",out_dongle/decomp") ? soft : hard).add(toAddr(Long.decode(line.substring(0, c))));
            }
        }
        soft.removeAll(hard);
        // The dongle's A5 parser keeps the parameter list it already has.
        Function keep = getFunctionAt(toAddr(0x01E047F4L));
        if (keep != null && keep.getName().equals("parse_a5_packet")) hard.add(keep.getEntryPoint());
        if (a.length > 3 && new File(a[3]).exists()) for (String line : Files.readAllLines(Path.of(a[3]), StandardCharsets.UTF_8)) {
            String[] c = line.split(",");
            if (c.length > 1 && c[0].startsWith("0x")) dropped.add(toAddr(Long.decode(c[0])) + "," + c[1]);
        }
        Options opt = currentProgram.getOptions("NovaLite");
        boolean full = !opt.getBoolean("paramsRebuilt", false);
        di = new DecompInterface();
        di.openProgram(currentProgram);
        // Callees first.
        List<Function> order = new ArrayList<>();
        Set<Function> seen = new HashSet<>();
        for (Function root : currentProgram.getFunctionManager().getFunctions(true)) {
            Deque<Object[]> st = new ArrayDeque<>();
            if (seen.add(root)) st.push(new Object[] { root, root.getCalledFunctions(monitor).iterator() });
            while (!st.isEmpty()) {
                @SuppressWarnings("unchecked") Iterator<Function> it = (Iterator<Function>) st.peek()[1];
                if (it.hasNext()) { Function c = it.next(); if (seen.add(c)) st.push(new Object[] { c, c.getCalledFunctions(monitor).iterator() }); }
                else order.add((Function) st.pop()[0]);
            }
        }
        List<Function> todo = new ArrayList<>();
        for (Function f : order) {
            Address at = f.getEntryPoint();
            if (f.isThunk() || f.isExternal() || hard.contains(at) || getInstructionAt(at) == null) continue;
            if (!full && f.getSignatureSource() == SourceType.DEFAULT) continue;
            HighFunction h = high(f);
            if (h == null) continue;
            int u = unexplained(h);
            boolean redo = soft.contains(at) ? u > 0 : full || u > 0 || f.hasCustomVariableStorage();
            if (redo && !slow.contains(at)) { remember(f, u); todo.add(f); }
        }
        int first = todo.size(), again = 0;
        for (Function f : todo) clear(f);
        for (Function f : todo) infer(f);
        for (int pass = 0; pass < 3; pass++) {
            List<Function> l = new ArrayList<>();
            for (Function f : order) {
                Address at = f.getEntryPoint();
                if (f.isThunk() || f.isExternal() || hard.contains(at) || getInstructionAt(at) == null) continue;
                HighFunction h = high(f);
                int u = h == null ? 0 : unexplained(h);
                if (u > 0) { remember(f, u); l.add(f); }
            }
            for (Function f : l) { clear(f); infer(f); again++; }
            if (l.isEmpty()) break;
        }
        int changed = 0, sum = 0;
        try (PrintWriter w = new PrintWriter(new File(a[1]), "UTF-8"); PrintWriter m = new PrintWriter(new File(a[2]), "UTF-8")) {
            w.println("addr,function,unexplained_before,unexplained_after,old,new");
            m.println("addr,function,old_index,new_index,register,name");
            for (Function f : order) {
                Address at = f.getEntryPoint();
                if (!old.containsKey(at)) continue;
                HighFunction h = high(f);
                int u = h == null ? -1 : unexplained(h);
                sum += Math.max(u, 0);
                String now = f.getSignature().getPrototypeString();
                if (!now.equals(oldProto.get(at))) { changed++; w.println("0x" + at + "," + f.getName() + "," + before.get(at) + "," + u + ",\"" + oldProto.get(at) + "\",\"" + now + "\""); }
                List<Old> l = old.get(at);
                for (int k = 0; k < l.size(); k++) {
                    int ni = 0;
                    for (Parameter p : f.getParameters()) if (same(l.get(k).reg, p.getRegister())) ni = p.getOrdinal() + 1;
                    if (l.get(k).reg == null && k < f.getParameterCount() && f.getParameter(k).getRegister() == null) ni = k + 1;
                    m.println("0x" + at + "," + f.getName() + "," + (k + 1) + "," + ni + "," + l.get(k).reg + "," + l.get(k).name);
                }
            }
        }
        di.dispose();
        opt.setBoolean("paramsRebuilt", true);
        println("FixParams: full=" + full + " inferred=" + first + " again=" + again + " changed=" + changed + " unexplained_registers_left=" + sum);
    }
}
