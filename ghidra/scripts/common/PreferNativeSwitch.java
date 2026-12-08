// @category NovaLite
// -postScript PreferNativeSwitch.java <report.csv> [timeoutSeconds]
// FixSwitchTables writes a jump table override (override::jmp_<addr>, labels case_N) for every tbb/tbh. With an
// override the decompiler must find the normalized switch variable on its own; when the index arithmetic was
// folded into the table address (e.g. cmd - 0x10) it fails and prints
// switch(table[idx] * 2) with byte*2 case labels. The decompiler's own recovery (the tables are in read-only
// memory) gets switch(cmd) with case 0x10, 0x11... Per function: drop all overrides and keep the native recovery if
// every table's destinations equal the override's (plus at most a default) and the function decompiles no worse
// (halt_baddata / unrecovered tables); otherwise try one table at a time with the others overridden.
// The listing (COMPUTED_JUMP references, function bodies) is not touched.
import java.io.*;
import java.util.*;
import ghidra.app.decompiler.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.pcode.HighFunction;
import ghidra.program.model.pcode.JumpTable;
import ghidra.program.model.symbol.*;

public class PreferNativeSwitch extends GhidraScript {
    private DecompInterface dec;
    private int timeout = 120;

    private static final class Ov { Address at; List<Address> cases; Ov(Address a, List<Address> c) { at = a; cases = c; } }

    private static final class Res {
        boolean ok; String c = ""; Map<Address, Set<Address>> tables = new HashMap<>();
        int bad() {
            int n = 0;
            for (String m : new String[] {"halt_baddata", "Could not recover jumptable", "Bad instruction"})
                for (int i = c.indexOf(m); i >= 0; i = c.indexOf(m, i + 1)) n++;
            return n;
        }
    }

    private Res decompile(Function f) {
        dec.flushCache();
        Res r = new Res();
        DecompileResults d = dec.decompileFunction(f, timeout, monitor);
        if (d == null || !d.decompileCompleted() || d.getDecompiledFunction() == null) return r;
        r.ok = true;
        r.c = d.getDecompiledFunction().getC();
        HighFunction hf = d.getHighFunction();
        if (hf != null && hf.getJumpTables() != null)
            for (JumpTable jt : hf.getJumpTables())
                r.tables.put(jt.getSwitchAddress(), new HashSet<>(Arrays.asList(jt.getCases())));
        return r;
    }

    private List<Ov> readOverrides(Function f) {
        SymbolTable st = currentProgram.getSymbolTable();
        List<Ov> out = new ArrayList<>();
        Namespace ov = st.getNamespace("override", f);
        if (ov == null) return out;
        for (Symbol s : st.getSymbols(ov)) {
            if (s.getSymbolType() != SymbolType.NAMESPACE || !s.getName().startsWith("jmp_")) continue;
            Namespace ns = (Namespace) s.getObject();
            TreeMap<Integer, Address> cases = new TreeMap<>();
            for (Symbol c : st.getSymbols(ns))
                if (c.getName().startsWith("case_")) cases.put(Integer.parseInt(c.getName().substring(5)), c.getAddress());
            out.add(new Ov(toAddr(s.getName().substring(4)), new ArrayList<>(cases.values())));
        }
        return out;
    }

    private void drop(Function f, Address at) throws Exception {
        SymbolTable st = currentProgram.getSymbolTable();
        Namespace ov = st.getNamespace("override", f);
        Namespace ns = ov == null ? null : st.getNamespace("jmp_" + at, ov);
        if (ns != null) ns.getSymbol().delete();
    }

    private void restore(Function f, Ov o) throws Exception {
        new JumpTable(o.at, new ArrayList<>(o.cases), true, 0).writeOverride(f);
    }

    private static boolean matches(Ov o, Res r) {
        Set<Address> n = r.tables.get(o.at);
        if (n == null) return false;
        Set<Address> want = new HashSet<>(o.cases);
        if (!n.containsAll(want)) return false;
        Set<Address> extra = new HashSet<>(n); extra.removeAll(want);
        return extra.size() <= 1;   // the default destination
    }

    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        if (a.length > 1) timeout = Integer.parseInt(a[1]);
        dec = new DecompInterface();
        dec.toggleCCode(true);
        dec.openProgram(currentProgram);
        int nativeKept = 0, restored = 0, funcs = 0;
        try (PrintWriter w = new PrintWriter(new File(a[0]), "UTF-8")) {
            w.println("switch,function,cases,result");
            List<Function> all = new ArrayList<>();
            for (Function f : currentProgram.getFunctionManager().getFunctions(true)) all.add(f);
            for (Function f : all) {
                List<Ov> ovs = readOverrides(f);
                if (ovs.isEmpty()) continue;
                funcs++;
                Res base = decompile(f);
                int baseBad = base.ok ? base.bad() : Integer.MAX_VALUE;
                Map<Ov, String> result = new LinkedHashMap<>();
                // Fast path: every table of the function recovered natively at once.
                for (Ov o : ovs) drop(f, o.at);
                Res together = decompile(f);
                boolean allOk = together.ok && together.bad() <= baseBad;
                for (Ov o : ovs) allOk &= together.ok && matches(o, together);
                if (allOk) {
                    for (Ov o : ovs) result.put(o, "native");
                } else {
                    // One table at a time, the others keeping their override: an unrecovered table can make the
                    // code after it unreachable and hide a later table that the decompiler does recover.
                    for (Ov o : ovs) restore(f, o);
                    List<Ov> nat = new ArrayList<>();
                    int bestBad = baseBad;
                    for (Ov o : ovs) {
                        drop(f, o.at);
                        Res r = decompile(f);
                        boolean ok = r.ok && matches(o, r) && r.bad() <= bestBad;
                        for (Ov p : nat) ok &= matches(p, r);
                        if (ok) { nat.add(o); bestBad = r.bad(); result.put(o, "native (alone)"); }
                        else {
                            restore(f, o);
                            result.put(o, !r.ok ? "override kept: decompile failed without it"
                                : r.tables.get(o.at) == null ? "override kept: decompiler does not recover it"
                                : !matches(o, r) ? "override kept: native destinations differ (" + r.tables.get(o.at).size() + " vs " + new HashSet<>(o.cases).size() + ")"
                                : "override kept: function decompiles worse without it (" + bestBad + " -> " + r.bad() + ")");
                        }
                    }
                }
                for (Map.Entry<Ov, String> e : result.entrySet()) {
                    Ov o = e.getKey();
                    if (e.getValue().startsWith("native")) nativeKept++; else restored++;
                    w.println(o.at + "," + f.getName() + "," + o.cases.size() + "," + e.getValue().replace(',', ';'));
                }
            }
        } finally { dec.dispose(); }
        println("PreferNativeSwitch: functions=" + funcs + " native=" + nativeKept + " overrideKept=" + restored);
    }
}
