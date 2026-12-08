// @category NovaLite
// -postScript ApplyLocalNames.java <local_names.csv> <high|medium> <report.csv>
// Renames decompiler local variables (naming/local_names_r*.csv, columns
// addr,function,old_name,old_type,new_name,confidence,evidence). Runs last in stage B, just before the export,
// because the decompiler's automatic names (uVar1, iVar2...) depend on every earlier type change. For each function
// the decompiler runs once; a row is applied only when the function has the expected name and the decompiled
// function has exactly one local symbol called old_name whose data type prints as old_type (guards against
// renumbering since the export the proposals were read from). A local that already carries new_name counts as same.
// Parameters are not touched here (ApplySignatures / ApplyParamTypes own them).
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.*;
import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.Function;
import ghidra.program.model.pcode.HighFunction;
import ghidra.program.model.pcode.HighFunctionDBUtil;
import ghidra.program.model.pcode.HighSymbol;
import ghidra.program.model.symbol.SourceType;

public class ApplyLocalNames extends GhidraScript {
    private static List<Map<String, String>> readCsv(String path) throws IOException {
        String s = Files.readString(new File(path).toPath(), StandardCharsets.UTF_8);
        if (!s.isEmpty() && s.charAt(0) == '\uFEFF') s = s.substring(1);
        List<List<String>> rows = new ArrayList<>();
        List<String> row = new ArrayList<>();
        StringBuilder f = new StringBuilder();
        boolean q = false;
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (q) {
                if (c == '"') { if (i + 1 < s.length() && s.charAt(i + 1) == '"') { f.append('"'); i++; } else q = false; }
                else f.append(c);
            } else if (c == '"') q = true;
            else if (c == ',') { row.add(f.toString()); f.setLength(0); }
            else if (c == '\n' || c == '\r') {
                if (c == '\r' && i + 1 < s.length() && s.charAt(i + 1) == '\n') i++;
                row.add(f.toString()); f.setLength(0);
                if (!(row.size() == 1 && row.get(0).isEmpty())) rows.add(row);
                row = new ArrayList<>();
            } else f.append(c);
        }
        if (f.length() > 0 || !row.isEmpty()) { row.add(f.toString()); rows.add(row); }
        List<Map<String, String>> out = new ArrayList<>();
        if (rows.isEmpty()) return out;
        List<String> head = rows.get(0);
        for (int r = 1; r < rows.size(); r++) {
            Map<String, String> m = new HashMap<>();
            for (int k = 0; k < head.size(); k++) m.put(head.get(k).trim(), k < rows.get(r).size() ? rows.get(r).get(k).trim() : "");
            out.add(m);
        }
        return out;
    }

    private static int rank(String c) {
        switch (c) { case "high": return 3; case "medium": return 2; case "low": return 1; default: return 0; }
    }

    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        int minimum = rank(a[1]);
        Map<String, List<Map<String, String>>> byFunc = new LinkedHashMap<>();
        int filtered = 0;
        for (Map<String, String> r : readCsv(a[0])) {
            if (rank(r.getOrDefault("confidence", "")) < minimum) { filtered++; continue; }
            byFunc.computeIfAbsent(r.get("addr"), k -> new ArrayList<>()).add(r);
        }
        int applied = 0, same = 0, mismatch = 0, missing = 0, notFound = 0, typeDiff = 0, ambiguous = 0, clash = 0, failed = 0, undone = 0;
        DecompInterface di = new DecompInterface();
        di.openProgram(currentProgram);
        try (PrintWriter w = new PrintWriter(new File(a[2]), "UTF-8")) {
            w.println("addr,function,old_name,new_name,result");
            for (Map.Entry<String, List<Map<String, String>>> e : byFunc.entrySet()) {
                Address at = toAddr(Long.decode(e.getKey()));
                Function f = getFunctionAt(at);
                String fn = e.getValue().get(0).get("function");
                if (f == null) { for (Map<String, String> r : e.getValue()) { missing++; w.println(key(r) + ",missing"); } continue; }
                if (!f.getName().equals(fn)) {
                    for (Map<String, String> r : e.getValue()) { mismatch++; w.println(key(r) + ",name_mismatch(" + f.getName() + ")"); }
                    continue;
                }
                DecompileResults res = di.decompileFunction(f, 120, monitor);
                HighFunction hf = res == null ? null : res.getHighFunction();
                if (hf == null) { for (Map<String, String> r : e.getValue()) { failed++; w.println(key(r) + ",decompile_failed"); } continue; }
                Map<String, List<HighSymbol>> locals = new HashMap<>();
                Iterator<HighSymbol> it = hf.getLocalSymbolMap().getSymbols();
                while (it.hasNext()) {
                    HighSymbol s = it.next();
                    if (s.isParameter()) continue;
                    locals.computeIfAbsent(s.getName(), k -> new ArrayList<>()).add(s);
                }
                Set<String> taken = new HashSet<>(locals.keySet());
                for (int i = 0; i < f.getParameterCount(); i++) taken.add(f.getParameter(i).getName());
                for (Map<String, String> r : e.getValue()) {
                    String oldName = r.get("old_name"), newName = r.get("new_name"), oldType = r.getOrDefault("old_type", "");
                    if (locals.containsKey(newName) && !locals.containsKey(oldName)) { same++; w.println(key(r) + ",same"); continue; }
                    List<HighSymbol> c = locals.get(oldName);
                    if (c == null) { notFound++; w.println(key(r) + ",old_name_not_found"); continue; }
                    if (c.size() != 1) { ambiguous++; w.println(key(r) + ",ambiguous"); continue; }
                    HighSymbol s = c.get(0);
                    String t = s.getDataType().getDisplayName();
                    if (!oldType.isEmpty() && !sameType(oldType, t)) {
                        typeDiff++; w.println(key(r) + ",type_differs(" + t + ")"); continue;
                    }
                    if (taken.contains(newName)) { clash++; w.println(key(r) + ",name_in_use"); continue; }
                    // A stored local the decompiler no longer shows (stale) may hold the new name. Without this check the update
                    // fails halfway and leaves temp_<hash> names or a missing parameter behind.
                    for (ghidra.program.model.listing.Variable v : f.getLocalVariables()) if (v.getName().equals(newName)) f.removeVariable(v);
                    // Storing a local that lives in a parameter's register makes Ghidra delete the parameter: put the list back.
                    List<ghidra.program.model.listing.Parameter> before = new ArrayList<>();
                    String listBefore = params(f);
                    boolean custom = f.hasCustomVariableStorage();
                    SourceType source = f.getSignatureSource();
                    for (ghidra.program.model.listing.Parameter p : f.getParameters()) {
                        if (p.isAutoParameter()) continue;
                        before.add(custom
                            ? new ghidra.program.model.listing.ParameterImpl(p.getName(), p.getDataType(), p.getVariableStorage(), currentProgram, p.getSource())
                            : new ghidra.program.model.listing.ParameterImpl(p.getName(), p.getFormalDataType(), currentProgram, p.getSource()));
                    }
                    String result;
                    try {
                        HighFunctionDBUtil.updateDBVariable(s, newName, null, SourceType.USER_DEFINED);
                        result = "applied";
                    } catch (Exception ex) {
                        result = "failed(" + ex.getClass().getSimpleName() + ")";
                    }
                    if (!params(f).equals(listBefore)) {
                        for (ghidra.program.model.listing.Variable v : f.getLocalVariables()) if (v.getName().equals(newName)) f.removeVariable(v);
                        f.replaceParameters(before, custom ? Function.FunctionUpdateType.CUSTOM_STORAGE : Function.FunctionUpdateType.DYNAMIC_STORAGE_FORMAL_PARAMS, true, source);
                        f.setSignatureSource(source);
                        result = params(f).equals(listBefore) ? "undone(parameter_register)" : "PARAMETERS_CHANGED";
                    }
                    if (result.equals("applied")) { taken.add(newName); taken.remove(oldName); applied++; }
                    else if (result.startsWith("failed")) failed++;
                    else undone++;
                    w.println(key(r) + "," + result);
                }
            }
        } finally {
            di.dispose();
        }
        println("ApplyLocalNames: applied=" + applied + " same=" + same + " filtered=" + filtered + " mismatch=" + mismatch
            + " missing=" + missing + " not_found=" + notFound + " type_differs=" + typeDiff + " ambiguous=" + ambiguous
            + " name_in_use=" + clash + " failed=" + failed + " undone=" + undone);
    }

    private static String params(Function f) {
        StringBuilder b = new StringBuilder();
        for (ghidra.program.model.listing.Parameter p : f.getParameters()) b.append(p.getDataType().getDisplayName()).append(' ').append(p.getName()).append(' ').append(p.getVariableStorage()).append(';');
        return b.toString();
    }

    /** The proposals read the element type from the declaration: "byte" for byte[10], "code *" for an untyped function pointer. */
    private static boolean sameType(String proposed, String actual) {
        String p = proposed.replace(" ", ""), t = actual.replace(" ", "");
        return p.equals(t) || p.equals(t.replaceAll("(\\[\\d+\\])+$", "")) || (p.equals("code*") && t.equals("undefined*"));
    }

    private static String key(Map<String, String> r) {
        return r.get("addr") + "," + r.get("function") + "," + r.get("old_name") + "," + r.get("new_name");
    }
}
