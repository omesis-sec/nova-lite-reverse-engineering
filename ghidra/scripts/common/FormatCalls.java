// @category NovaLite
// -postScript FormatCalls.java <report.csv> <function:format-index>...
// printf-like functions (log_printf, log_with_level, ...): reads the format string of each call and overrides the call's
// prototype with the arguments the string asks for. The decompiler alone drops variadic arguments it is not sure about.
// Each argument pair is name:index: the function and the 0-based index of its format parameter (the last fixed one).
import java.io.*;
import java.util.*;
import ghidra.app.decompiler.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.pcode.*;
import ghidra.program.model.symbol.*;

public class FormatCalls extends GhidraScript {
    private String text(long at) {
        StringBuilder b = new StringBuilder();
        try {
            for (int k = 0; k < 400; k++) {
                int c = getByte(toAddr(at + k)) & 0xff;
                if (c == 0) return b.length() == 0 ? null : b.toString();
                b.append((char) c);
            }
        } catch (Exception e) { return null; }
        return null;
    }

    private Long constant(Varnode v, int depth) {
        if (v == null || depth > 6) return null;
        if (v.isConstant()) return v.getOffset();
        PcodeOp d = v.getDef();
        if (d == null) return null;
        switch (d.getOpcode()) {
            case PcodeOp.COPY: case PcodeOp.CAST: return constant(d.getInput(0), depth + 1);
            case PcodeOp.PTRSUB: {
                Long x = constant(d.getInput(0), depth + 1), y = constant(d.getInput(1), depth + 1);
                return x == null || y == null ? null : Long.valueOf((x + y) & 0xffffffffL);
            }
            default: return null;
        }
    }

    @Override public void run() throws Exception {
        String[] a = getScriptArgs();
        Map<Address, Integer> fns = new LinkedHashMap<>();
        for (int k = 1; k < a.length; k++) {
            String[] p = a[k].split(":");
            for (Function f : getGlobalFunctions(p[0])) fns.put(f.getEntryPoint(), Integer.parseInt(p[1]));
        }
        DataTypeManager dtm = currentProgram.getDataTypeManager();
        DecompInterface di = new DecompInterface();
        di.openProgram(currentProgram);
        Set<Function> callers = new TreeSet<>(Comparator.comparing(Function::getEntryPoint));
        for (Address at : fns.keySet()) callers.addAll(getFunctionAt(at).getCallingFunctions(monitor));
        int set = 0, unknown = 0;
        try (PrintWriter w = new PrintWriter(new File(a[0]), "UTF-8")) {
            w.println("call,function,callee,args,format");
            for (Function f : callers) {
                DecompileResults r = di.decompileFunction(f, 120, monitor);
                HighFunction h = r == null ? null : r.getHighFunction();
                if (h == null) continue;
                Iterator<PcodeOpAST> it = h.getPcodeOps();
                List<Object[]> todo = new ArrayList<>();
                while (it.hasNext()) {
                    PcodeOpAST op = it.next();
                    if (op.getOpcode() != PcodeOp.CALL) continue;
                    Integer idx = fns.get(op.getInput(0).getAddress());
                    if (idx == null || op.getNumInputs() < idx + 2) continue;
                    Function callee = getFunctionAt(op.getInput(0).getAddress());
                    Long c = constant(op.getInput(idx + 1), 0);
                    String s = c == null ? null : text(c);
                    if (s == null) { unknown++; w.println(op.getSeqnum().getTarget() + "," + f.getName() + "," + callee.getName() + ",?,"); continue; }
                    List<DataType> args = new ArrayList<>();
                    for (int k = 0; k < s.length(); k++) {
                        if (s.charAt(k) != '%') continue;
                        k++;
                        while (k < s.length() && "0123456789-+ #.lhz*".indexOf(s.charAt(k)) >= 0) { if (s.charAt(k) == '*') args.add(IntegerDataType.dataType); k++; }
                        if (k >= s.length()) break;
                        switch (s.charAt(k)) {
                            case '%': break;
                            case 's': args.add(new PointerDataType(CharDataType.dataType, 4, dtm)); break;
                            case 'd': case 'i': case 'c': args.add(IntegerDataType.dataType); break;
                            case 'p': args.add(new PointerDataType(VoidDataType.dataType, 4, dtm)); break;
                            default: args.add(UnsignedIntegerDataType.dataType); break;
                        }
                    }
                    todo.add(new Object[] { op.getSeqnum().getTarget(), callee, args, s });
                }
                for (Object[] t : todo) {
                    Function callee = (Function) t[1];
                    @SuppressWarnings("unchecked") List<DataType> args = (List<DataType>) t[2];
                    FunctionDefinitionDataType fd = new FunctionDefinitionDataType(callee.getSignature(true), dtm);
                    List<ParameterDefinition> ps = new ArrayList<>(Arrays.asList(fd.getArguments()));
                    int n = 0;
                    for (DataType dt : args) ps.add(new ParameterDefinitionImpl("arg" + (++n), dt, null));
                    fd.setArguments(ps.toArray(new ParameterDefinition[0]));
                    fd.setVarArgs(false);
                    fd.setCallingConvention(callee.getCallingConventionName());
                    HighFunctionDBUtil.writeOverride(f, (Address) t[0], fd);
                    set++;
                    w.println(t[0] + "," + f.getName() + "," + callee.getName() + "," + args.size() + ",\"" + ((String) t[3]).replaceAll("[\\x00-\\x1f]", " ").replace("\"", "\"\"") + "\"");
                }
            }
        }
        di.dispose();
        println("FormatCalls: overridden=" + set + " format_not_constant=" + unknown);
    }
}
