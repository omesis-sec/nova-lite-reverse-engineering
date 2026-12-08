// @category Ctrl
// PostScript, after SeedCtrl.java. Optional arg 0: output CSV filename;
// optional arg 1: overrides CSV (addr,type,n,targets,evidence).
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.regex.*;
import ghidra.app.script.GhidraScript;
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.cmd.function.CreateFunctionCmd;
import ghidra.program.model.address.*;
import ghidra.program.model.data.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.pcode.JumpTable;
import ghidra.program.model.symbol.*;

public class FixSwitchTablesCtrl extends GhidraScript {
    private static final long BASE = 0x01e00120L;
    private static final int MAX_ENTRIES = 512, MAX_DISTANCE = 0x20000;
    private Address base, imageEnd;
    private AddressSet image;
    private final Set<Address> done = new HashSet<>();
    private final Set<Function> touched = new HashSet<>();
    private int corrected, rejected, unowned, overlaps, removedFunctions, passes;
    private static final Pattern GUARD = Pattern.compile(
        "\\b(r\\d+)\\s*(>=|>)\\s*(0x[0-9a-f]+|[0-9]+)\\b", Pattern.CASE_INSENSITIVE);
    private static final Pattern COPY = Pattern.compile(
        "^\\s*(r\\d+)\\s*=\\s*(r\\d+)\\s*(?:(<<)\\s*(?:0x)?1)?\\s*$", Pattern.CASE_INSENSITIVE);
    private static final Pattern REGISTER = Pattern.compile("\\br\\d+\\b", Pattern.CASE_INSENSITIVE);
    private static class Plan {
        Address at, table;
        int width, n;
        String source;
        ArrayList<Address> targets = new ArrayList<>();
    }

    private boolean inImage(Address a) {
        return a != null && image.contains(a);
    }
    private boolean isTable(Instruction i) {
        return i != null && tbWidth(i) != 0;
    }
    // The JieLi module's mnemonic may include the operand text ("tbh [r2]"), so match on the rendered prefix.
    private int tbWidth(Instruction i) {
        String t = i.toString().trim().toLowerCase(Locale.ROOT);
        if (t.startsWith("tbb")) return 1;
        if (t.startsWith("tbh")) return 2;
        return 0;
    }
    private int entry(Address a, int width) throws Exception {
        return width == 1 ? currentProgram.getMemory().getByte(a) & 0xff :
            currentProgram.getMemory().getShort(a) & 0xffff;
    }
    private boolean validate(Plan p) throws Exception {
        p.targets.clear();
        if (p.n <= 0 || p.n > MAX_ENTRIES || !inImage(p.table.add((long)p.width*p.n - 1))) return false;
        // inst_next is both the table base and the origin for unsigned halfword offsets.
        // pi32v2_gen.sinc:2186..2205: tbh loads at inst_next + BYTE index (no implicit <<1).
        if(!currentProgram.getMemory().getBlock(p.at).contains(p.table.add((long)p.width*p.n-1)))return false;
        Address after = p.table.add((long)p.width*p.n);
        FunctionIterator protectedFunctions=currentProgram.getFunctionManager().getFunctions(new AddressSet(p.table,after.subtract(1)),true);
        while(protectedFunctions.hasNext())
            if(protectedFunctions.next().getSymbol().getSource()==SourceType.USER_DEFINED)return false;
        for (int k = 0; k < p.n; k++) {
            int delta = 2 * entry(p.table.add((long)k*p.width), p.width);
            Address target = p.table.add(delta);
            if ((target.getOffset() & 1) != 0 || target.compareTo(after) < 0 ||
                delta > MAX_DISTANCE || !inImage(target) ||
                !currentProgram.getMemory().getBlock(p.at).contains(target)) return false;
            p.targets.add(target); // Keep duplicates: case labels depend on entry order.
        }
        return true;
    }
    private Plan plan(Instruction tb) throws Exception {
        Plan p = new Plan();
        p.at = tb.getAddress(); p.table = tb.getMaxAddress().add(1);
        p.width = tbWidth(tb);
        Matcher reg = REGISTER.matcher(tb.toString());
        String index = reg.find() ? reg.group().toLowerCase(Locale.ROOT) : "";
        boolean scaled = false;
        Instruction prev = tb;
        Function owner = currentProgram.getFunctionManager().getFunctionContaining(p.at);
        for (int k = 0; k < 16; k++) {
            Instruction i = currentProgram.getListing().getInstructionBefore(prev.getAddress());
            if (i == null || !i.getMaxAddress().add(1).equals(prev.getAddress()) ||
                (owner != null && !owner.getBody().contains(i.getAddress()))) break;
            String text = i.toString().toLowerCase(Locale.ROOT);
            Matcher guard = GUARD.matcher(text);
            if (i.getFlowType().isConditional() && !text.startsWith("ifs") &&
                guard.find() && guard.group(1).equals(index) && (p.width==1 || scaled)) {
                Address[] flows = i.getFlows();
                if (flows.length == 1 && inImage(flows[0]) &&
                    (flows[0].compareTo(i.getAddress()) < 0 || flows[0].compareTo(p.table) >= 0)) {
                    String literal = guard.group(3);
                    long bound = Long.parseLong(literal.replaceFirst("^0x", ""), literal.startsWith("0x") ? 16 : 10);
                    long n = bound + (guard.group(2).equals(">") ? 1 : 0);
                    if (n > 0 && n <= MAX_ENTRIES) {
                        p.n = (int)n;
                        p.source = "guard@" + i.getAddress() + ":" + text;
                        println("GUARD " + i.getAddress() + " " + text);
                        for (int op = 0; op < i.getNumOperands(); op++)
                            println("  operand[" + op + "]=" + i.getDefaultOperandRepresentation(op));
                        if (validate(p) && (flows[0].compareTo(p.table) < 0 ||
                            flows[0].compareTo(p.table.add((long)p.n*p.width)) >= 0)) return p;
                        // A matching guard with inconsistent destinations is not overridden by a guess.
                        return null;
                    }
                }
            }
            if (i.getFlowType().isCall() || i.getFlowType().isJump() && !i.getFlowType().isConditional() ||
                i.getFlowType().isTerminal()) break;
            Matcher copy = COPY.matcher(text);
            if (copy.matches() && copy.group(1).equals(index)) {
                if(copy.group(3)!=null) {
                    if(p.width!=2 || scaled)return null; // Only one <<1 from logical index to byte index.
                    scaled=true;
                }
                index = copy.group(2);
            }
            else {
                // Stop if the index has an intervening definition we cannot trace safely.
                for (Object result : i.getResultObjects())
                    if (result.toString().equalsIgnoreCase(index)) return null;
            }
            prev = i;
        }
        return p.width==1 || scaled ? heuristic(p) : null;
    }
    private Plan heuristic(Plan p) throws Exception {
        // Self-consistent boundary: table bytes must stop at the earliest case destination.
        // Thus n <= min(e) for tbh and n <= 2*min(e) for tbb.
        int boundary = Integer.MAX_VALUE;
        for (int n = 1; n <= MAX_ENTRIES; n++) {
            Address a = p.table.add((long)(n - 1)*p.width);
            if (!inImage(a.add(p.width - 1))) return null;
            boundary = Math.min(boundary, 2 * entry(a, p.width) / p.width);
            if (boundary < n || boundary == 0) return null;
            if (boundary == n) {
                p.n = n; p.source = "heuristic:earliest-target=table-end";
                return validate(p) ? p : null;
            }
        }
        return null;
    }
    private void decode(Address a) {
        DisassembleCommand cmd = new DisassembleCommand(a, image, true);
        cmd.enableCodeAnalysis(false);
        cmd.applyTo(currentProgram, monitor);
    }
    private void repair(Plan p) throws Exception {
        Listing listing = currentProgram.getListing();
        Function owner = currentProgram.getFunctionManager().getFunctionContaining(p.at);
        Address last = p.table.add((long)p.n*p.width - 1);
        // Automatic analysis may have mistaken table bytes for tiny functions.
        FunctionIterator funcs = currentProgram.getFunctionManager().getFunctions(new AddressSet(p.table, last), true);
        List<Address> bogus = new ArrayList<>();
        while (funcs.hasNext()) bogus.add(funcs.next().getEntryPoint());
        for (Address a : bogus) { currentProgram.getFunctionManager().removeFunction(a); removedFunctions++; }
        clearListing(p.table, last);
        DataType element = p.width == 1 ? ByteDataType.dataType : WordDataType.dataType;
        createData(p.table, new ArrayDataType(element, p.n, p.width));
        // Clear all overlapping erroneous instructions before decoding any target.
        // Otherwise decoding an earlier case can immediately recreate the same obstruction.
        for (Address target : new TreeSet<>(p.targets)) {
            Instruction conflict = listing.getInstructionContaining(target);
            if (conflict != null && !conflict.getAddress().equals(target)) {
                clearListing(conflict.getMinAddress(), conflict.getMaxAddress()); overlaps++;
            }
        }
        for (Address target : new TreeSet<>(p.targets)) decode(target);
        Instruction tb = listing.getInstructionAt(p.at);
        if (tb == null) throw new IllegalStateException("Switch instruction was cleared at " + p.at);
        // Override stale CALL interpretations of this indirect branch, preserving its SLEIGH.
        tb.setFlowOverride(FlowOverride.BRANCH);
        for (Reference r : currentProgram.getReferenceManager().getReferencesFrom(p.at))
            if (r.getReferenceType().isFlow()) currentProgram.getReferenceManager().delete(r);
        for (Address target : new LinkedHashSet<>(p.targets))
            currentProgram.getReferenceManager().addMemoryReference(p.at, target, RefType.COMPUTED_JUMP,
                SourceType.USER_DEFINED, -1);
        if (owner == null) owner = createFunction(p.at, null);
        if (owner != null) {
            // Ghidra 12.1.4: the fourth argument is the optional label display format (0 = default).
            new JumpTable(p.at, p.targets, true, 0).writeOverride(owner);
            CreateFunctionCmd.fixupFunctionBody(currentProgram, owner, monitor);
            touched.add(owner);
        } else { unowned++; println("WARNING no owning function for switch " + p.at); }
        corrected++;
        println("FIXED " + p.at + " offset=0x" + Long.toHexString(p.at.subtract(base)) +
            " " + (p.width == 1 ? "tbb" : "tbh") + " n=" + p.n + " source=" + p.source +
            " targets=" + p.targets);
    }
    private String csv(String s) { return "\"" + s.replace("\"", "\"\"") + "\""; }
    // One physical line per record; evidence may contain quoted commas and doubled quotes.
    private static List<String> parseCsvRecord(String line) throws IOException {
        List<String> fields = new ArrayList<>();
        StringBuilder field = new StringBuilder();
        boolean quoted = false, closed = false;
        for (int k = 0; k < line.length(); k++) {
            char c = line.charAt(k);
            if (quoted) {
                if (c == '"') {
                    if (k + 1 < line.length() && line.charAt(k + 1) == '"') {
                        field.append('"'); k++;
                    } else { quoted = false; closed = true; }
                } else field.append(c);
            } else if (c == ',') {
                fields.add(field.toString()); field.setLength(0); closed = false;
            } else if (c == '"' && field.length() == 0 && !closed) quoted = true;
            else if (closed || c == '"') throw new IOException("Malformed CSV quoting");
            else field.append(c);
        }
        if (quoted) throw new IOException("Unterminated CSV quote (multiline records are not supported)");
        fields.add(field.toString());
        return fields;
    }
    private Address overrideAddress(String text) throws IOException {
        String value = text.trim();
        if (!value.matches("(?i)(?:0x)?[0-9a-f]{1,8}"))
            throw new IOException("Invalid override address: " + text);
        return toAddr(Long.parseLong(value.replaceFirst("(?i)^0x", ""), 16));
    }
    private Map<Address, Plan> loadOverrides(String path) throws Exception {
        Map<Address, Plan> result = new LinkedHashMap<>();
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                new FileInputStream(path), StandardCharsets.UTF_8))) {
            String header = reader.readLine();
            if (header != null && header.startsWith("\ufeff")) header = header.substring(1);
            if (header == null || !parseCsvRecord(header).equals(
                    Arrays.asList("addr", "type", "n", "targets", "evidence")))
                throw new IOException("Expected override header: addr,type,n,targets,evidence");
            String line; int lineNumber = 1;
            while ((line = reader.readLine()) != null) {
                lineNumber++;
                if (line.trim().isEmpty()) continue;
                monitor.checkCancelled();
                try {
                    List<String> fields = parseCsvRecord(line);
                    if (fields.size() != 5)
                        throw new IOException("Expected five fields");
                    Plan p = new Plan(); p.at = overrideAddress(fields.get(0));
                    String type = fields.get(1).trim();
                    p.width = type.equals("tbb") ? 1 : type.equals("tbh") ? 2 : 0;
                    if (p.width == 0 || !fields.get(2).matches("[0-9]+"))
                        throw new IOException("Invalid type or entry count");
                    p.n = Integer.parseInt(fields.get(2));
                    Instruction tb = currentProgram.getListing().getInstructionAt(p.at);
                    if (!inImage(p.at) || tb == null || tbWidth(tb) != p.width)
                        throw new IOException("Override does not identify the stated switch instruction");
                    p.table = tb.getMaxAddress().add(1);
                    ArrayList<Address> supplied = new ArrayList<>();
                    for (String target : fields.get(3).split(";", -1))
                        supplied.add(overrideAddress(target));
                    if (supplied.size() != p.n || !validate(p) || !p.targets.equals(supplied))
                        throw new IOException("Override count/targets do not match validated table bytes");
                    p.source = "override";
                    if (result.putIfAbsent(p.at, p) != null)
                        throw new IOException("Duplicate override address");
                    println("OVERRIDE " + p.at + " evidence=" + fields.get(4));
                } catch (Exception e) {
                    throw new IOException(path + ":" + lineNumber + ": " + e.getMessage(), e);
                }
            }
        }
        return result;
    }
    @Override public void run() throws Exception {
        if (!currentProgram.getLanguageID().toString().equals("pi32v2:LE:32:default"))
            throw new IllegalArgumentException("Expected pi32v2:LE:32:default");
        base = toAddr(BASE); imageEnd = base.add(361160 - 1);
        if (!currentProgram.getMemory().contains(base) || !currentProgram.getMemory().contains(imageEnd))
            throw new IllegalStateException("Expected complete controller app.bin at 0x01e00120");
        image = new AddressSet();
        for(ghidra.program.model.mem.MemoryBlock b:currentProgram.getMemory().getBlocks())
            if(b.isInitialized()&&b.isExecute())image.add(b.getStart(),b.getEnd());
        // Validate the complete file before any repair mutates the program.
        Map<Address, Plan> overrides = getScriptArgs().length > 1 ?
            loadOverrides(getScriptArgs()[1]) : Collections.emptyMap();
        List<String> rows = new ArrayList<>(); rows.add("addr,offset,tipo,n,fonte,destinos");
        boolean progress;
        do {
            progress = false; passes++;
            List<Address> pending = new ArrayList<>();
            InstructionIterator it = currentProgram.getListing().getInstructions(image, true);
            while (it.hasNext()) {
                Instruction i = it.next();
                if (isTable(i) && !done.contains(i.getAddress()))
                    pending.add(i.getAddress());
            }
            for (Address a : pending) {
                monitor.checkCancelled();
                Instruction tb = currentProgram.getListing().getInstructionAt(a);
                if (!isTable(tb)) continue; // An earlier repair removed a false instruction in table data.
                Plan p = overrides.get(a);
                if (p != null) {
                    if (!validate(p)) throw new IOException("Override no longer validates at " + a);
                } else p = plan(tb);
                if (p == null) { println("REJECTED switch " + a + " (no validated size/destinations)"); continue; }
                repair(p); done.add(a); progress = true;
                rows.add(csv(a.toString()) + ",0x" + Long.toHexString(a.subtract(base)) + "," +
                    (p.width == 1 ? "tbb" : "tbh") + "," + p.n + "," + csv(p.source) + "," + csv(p.targets.toString()));
            }
        } while (progress);
        for (Address a : overrides.keySet())
            if (!done.contains(a)) throw new IOException("Override was not applied at " + a);
        // Recompute after the complete reference graph is available (nested switches).
        for (Function f : touched) CreateFunctionCmd.fixupFunctionBody(currentProgram, f, monitor);
        InstructionIterator it = currentProgram.getListing().getInstructions(image, true);
        while (it.hasNext()) {
            Instruction i = it.next();
            if (isTable(i) && !done.contains(i.getAddress())) rejected++;
        }
        if (getScriptArgs().length > 0) {
            try (PrintWriter out = new PrintWriter(new OutputStreamWriter(
                    new FileOutputStream(getScriptArgs()[0]), StandardCharsets.UTF_8))) {
                for (String row : rows) out.println(row);
            }
        }
        int constructors = 0;
        Iterator<Bookmark> bookmarks = currentProgram.getBookmarkManager().getBookmarksIterator("Error");
        while (bookmarks.hasNext()) {
            Bookmark b = bookmarks.next();
            if (inImage(b.getAddress()) && b.getComment() != null &&
                b.getComment().contains("Unable to resolve constructor")) constructors++;
        }
        println("FixSwitchTablesCtrl: fixed=" + corrected + " remaining=" + rejected + " passes=" + passes +
            " unowned=" + unowned + " overlappingInstructionsCleared=" + overlaps +
            " tableFunctionsRemoved=" + removedFunctions + " functions=" +
            currentProgram.getFunctionManager().getFunctionCount() +
            " constructorErrorBookmarks=" + constructors + " (bookmarks may include stale analysis errors)");
    }
}
