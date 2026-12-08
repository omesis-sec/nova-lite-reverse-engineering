// @category NovaLite
// -postScript ApplySignatures.java <signatures.csv> <high|medium> <report.csv>
// Applies SDK function prototypes (naming/signatures_r*.csv, columns addr,name,prototype,confidence,
// source,notes). Prototypes use only basic C types (void, [un]signed char, [unsigned] short, [unsigned] int,
// [unsigned] long long, float, double, pointers to them, void *), so they are parsed here with a small grammar
// instead of the C parser. A prototype is applied only when the function at addr still has the expected name; the
// calling convention is kept. Rows below the minimum confidence are skipped.
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.*;
import java.util.regex.*;
import ghidra.app.cmd.function.ApplyFunctionSignatureCmd;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.Function;
import ghidra.program.model.symbol.SourceType;

public class ApplySignatures extends GhidraScript {
    private static final Pattern PROTO = Pattern.compile("^\\s*(.+?)\\(\\s*(.*?)\\s*\\)\\s*;?\\s*$");
    private static final Pattern IDENT = Pattern.compile("[A-Za-z_][A-Za-z0-9_]*");
    private DataTypeManager dtm;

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

    private static DataType base(String t) {
        switch (t) {
            case "void": return VoidDataType.dataType;
            case "char": return CharDataType.dataType;
            case "signed char": return SignedCharDataType.dataType;
            case "unsigned char": return UnsignedCharDataType.dataType;
            case "short": return ShortDataType.dataType;
            case "unsigned short": return UnsignedShortDataType.dataType;
            case "int": return IntegerDataType.dataType;
            case "unsigned int": return UnsignedIntegerDataType.dataType;
            case "long long": return LongLongDataType.dataType;
            case "unsigned long long": return UnsignedLongLongDataType.dataType;
            case "float": return FloatDataType.dataType;
            case "double": return DoubleDataType.dataType;
            default: return null;
        }
    }

    // "unsigned char **" -> pointer(pointer(uchar)); null when the base type is not allowed.
    private DataType type(String t) {
        String s = t.trim().replaceAll("\\s+", " ");
        int stars = 0;
        while (s.endsWith("*")) { stars++; s = s.substring(0, s.length() - 1).trim(); }
        DataType dt = base(s);
        if (dt == null) return null;
        if (stars == 0 && dt instanceof VoidDataType) return dt;   // only valid as a return type; checked by caller
        for (int k = 0; k < stars; k++) dt = new PointerDataType(dt, 4, dtm);
        return dt;
    }

    // Splits "unsigned char *buf" into type "unsigned char *" and name "buf".
    private static String[] split(String decl) {
        String d = decl.trim();
        Matcher m = Pattern.compile("^(.*?)([A-Za-z_][A-Za-z0-9_]*)$").matcher(d);
        if (!m.matches()) return null;
        String t = m.group(1).trim();
        if (t.isEmpty()) return null;
        return new String[] { t, m.group(2) };
    }

    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        dtm = currentProgram.getDataTypeManager();
        int minimum = rank(a[1]);
        int applied = 0, same = 0, filtered = 0, mismatch = 0, missing = 0, bad = 0, failed = 0;
        try (PrintWriter w = new PrintWriter(new File(a[2]), "UTF-8")) {
            w.println("addr,name,result");
            for (Map<String, String> r : readCsv(a[0])) {
                String name = r.get("name");
                if (rank(r.getOrDefault("confidence", "")) < minimum) { filtered++; continue; }
                Address at = toAddr(Long.decode(r.get("addr")));
                Function f = getFunctionAt(at);
                if (f == null) { missing++; w.println(at + "," + name + ",missing"); continue; }
                if (!f.getName().equals(name)) { mismatch++; w.println(at + "," + name + ",name_mismatch(" + f.getName() + ")"); continue; }
                Matcher m = PROTO.matcher(r.get("prototype"));
                String[] head = m.matches() ? split(m.group(1)) : null;
                if (head == null || !head[1].equals(name)) { bad++; w.println(at + "," + name + ",bad_prototype"); continue; }
                // "int __logcall f(...)": calling convention other than the default.
                Matcher cm = Pattern.compile("^(.*?)\\s*(__[a-z]+)$").matcher(head[0]);
                String conv = cm.matches() ? cm.group(2) : null;
                DataType ret = type(conv == null ? head[0] : cm.group(1));
                List<ParameterDefinition> params = new ArrayList<>();
                boolean ok = ret != null;
                String plist = m.group(2);
                boolean varArgs = plist.endsWith("...");
                if (varArgs) plist = plist.substring(0, plist.length() - 3).trim().replaceAll(",$", "").trim();
                if (ok && !plist.isEmpty() && !plist.equals("void")) {
                    Set<String> seen = new HashSet<>();
                    for (String p : plist.split(",")) {
                        String[] pd = split(p);
                        DataType pt = pd == null ? null : type(pd[0]);
                        if (pt == null || pt instanceof VoidDataType || !seen.add(pd[1])) { ok = false; break; }
                        params.add(new ParameterDefinitionImpl(pd[1], pt, null));
                    }
                }
                if (!ok) { bad++; w.println(at + "," + name + ",bad_prototype"); continue; }
                FunctionDefinitionDataType fd = new FunctionDefinitionDataType(name, dtm);
                fd.setReturnType(ret);
                fd.setArguments(params.toArray(new ParameterDefinition[0]));
                fd.setVarArgs(varArgs);
                if (conv != null && !conv.equals(f.getCallingConventionName())) f.setCallingConvention(conv);
                if (f.getSignature().hasVarArgs() == varArgs && f.getSignature().isEquivalentSignature(fd)) { same++; w.println(at + "," + name + ",same"); continue; }
                ApplyFunctionSignatureCmd cmd = new ApplyFunctionSignatureCmd(at, fd, SourceType.USER_DEFINED);
                if (cmd.applyTo(currentProgram, monitor)) { applied++; w.println(at + "," + name + ",applied"); }
                else { failed++; w.println(at + "," + name + ",failed(" + cmd.getStatusMsg() + ")"); }
            }
        }
        println("ApplySignatures: applied=" + applied + " same=" + same + " filtered=" + filtered + " mismatch=" + mismatch
            + " missing=" + missing + " bad=" + bad + " failed=" + failed);
    }
}
