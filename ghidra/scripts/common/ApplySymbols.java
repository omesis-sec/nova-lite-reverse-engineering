// @category NovaLite
// -postScript ApplySymbols.java <symbols-directory> <dongle|controller>
// Applies the published symbol tables to a program that already has its functions: <fw>_functions.csv (addr,name,size,module),
// <fw>_data.csv (addr,name,kind) and <fw>_parameters.csv (function_addr,index,name; index counts from 1). Functions that do
// not exist, and addresses outside memory, are counted and skipped. Names contain no commas, so the CSV needs no quoting.
import java.nio.file.*;
import java.util.List;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.SourceType;

public class ApplySymbols extends GhidraScript {
    private List<String> rows(String file) throws Exception {
        List<String> l = Files.readAllLines(Paths.get(getScriptArgs()[0], getScriptArgs()[1] + file));
        return l.subList(1, l.size());
    }

    @Override public void run() throws Exception {
        int named = 0, missing = 0, data = 0, params = 0, skipped = 0;
        for (String s : rows("_functions.csv")) {
            monitor.checkCancelled();
            String[] c = s.split(",");
            Function f = getFunctionAt(toAddr(Long.decode(c[0])));
            if (f == null) { missing++; continue; }
            if (!f.getName().equals(c[1])) f.setName(c[1], SourceType.USER_DEFINED);
            named++;
        }
        for (String s : rows("_data.csv")) {
            monitor.checkCancelled();
            String[] c = s.split(",");
            Address a = toAddr(Long.decode(c[0]));
            if (!currentProgram.getMemory().contains(a)) { skipped++; continue; }
            createLabel(a, c[1], true, SourceType.USER_DEFINED);
            data++;
        }
        for (String s : rows("_parameters.csv")) {
            monitor.checkCancelled();
            String[] c = s.split(",");
            Function f = getFunctionAt(toAddr(Long.decode(c[0])));
            int i = Integer.parseInt(c[1]) - 1;
            if (f == null || f.getParameterCount() <= i) { skipped++; continue; }
            try {
                f.getParameter(i).setName(c[2], SourceType.USER_DEFINED);
                params++;
            } catch (ghidra.util.exception.DuplicateNameException e) {
                skipped++;
            }
        }
        println("ApplySymbols: functions=" + named + " missing=" + missing + " data=" + data + " parameters=" + params
            + " skipped=" + skipped);
    }
}
