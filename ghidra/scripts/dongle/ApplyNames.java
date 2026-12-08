// @category Dongle
// -postScript ApplyNames.java <names.csv> <high|medium|low>
// Offline proposals only; preserves verified labels and requires an exact old-name match.
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.*;
import java.util.regex.Pattern;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.CommentType;
import ghidra.program.model.listing.Function;
import ghidra.program.model.symbol.SourceType;

public class ApplyNames extends GhidraScript {
    private static final Pattern IDENTIFIER = Pattern.compile("[A-Za-z_][A-Za-z0-9_]*");
    private static final List<String> HEADER = List.of(
        "addr", "current_name", "new_name", "confidence", "category", "evidence");

    private static int rank(String confidence) {
        switch (confidence) {
            case "high": return 3;
            case "medium": return 2;
            case "low": return 1;
            default: throw new IllegalArgumentException("Invalid confidence: " + confidence);
        }
    }

    // RFC 4180 quoting, escaped quotes, embedded newlines, CRLF and optional UTF-8 BOM.
    private static List<List<String>> readCsv(File file) throws IOException {
        String s = Files.readString(file.toPath(), StandardCharsets.UTF_8);
        if (s.startsWith("\ufeff")) s = s.substring(1);
        List<List<String>> rows = new ArrayList<>();
        List<String> row = new ArrayList<>();
        StringBuilder field = new StringBuilder();
        boolean quoted = false, closed = false, started = false;
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (quoted) {
                if (c == '"') {
                    if (i + 1 < s.length() && s.charAt(i + 1) == '"') {
                        field.append('"'); i++;
                    } else { quoted = false; closed = true; }
                } else field.append(c);
            } else if (c == ',' || c == '\r' || c == '\n') {
                row.add(field.toString()); field.setLength(0);
                closed = false; started = false;
                if (c != ',') {
                    rows.add(row); row = new ArrayList<>();
                    if (c == '\r' && i + 1 < s.length() && s.charAt(i + 1) == '\n') i++;
                }
            } else if (c == '"' && !started && !closed) {
                quoted = true; started = true;
            } else {
                if (closed || c == '"') throw new IOException("Malformed CSV quoting");
                started = true; field.append(c);
            }
        }
        if (quoted) throw new IOException("Unterminated CSV field");
        if (started || closed || field.length() > 0 || !row.isEmpty()) {
            row.add(field.toString()); rows.add(row);
        }
        return rows;
    }

    @Override public void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length != 2) {
            throw new IllegalArgumentException("Usage: ApplyNames.java <names.csv> <high|medium|low>");
        }
        int minimum = rank(args[1]);
        File config = new File(getSourceFile().getAbsolutePath()).getParentFile().getParentFile();
        File labels = new File(config, "labels.json");
        if (!labels.isFile()) throw new IOException("Required verified labels missing: " + labels);
        Set<Long> protectedAddresses = new HashSet<>();
        Set<String> protectedNames = new HashSet<>();
        for (Object obj : DongleSupport.array(DongleSupport.json(labels))) {
            Map<String, Object> label = DongleSupport.object(obj);
            protectedAddresses.add(DongleSupport.number(label.get("addr")));
            protectedNames.add(DongleSupport.str(label, "name", ""));
            // labels.json is authoritative: keep a labelled function's name in step with it on a saved project too
            // (stage A applied the label once; a later edit of labels.json would otherwise never reach stage B).
            String kind = DongleSupport.str(label, "kind", "");
            if (kind.equals("function") || kind.equals("external_function")) {
                Function lf = getFunctionAt(currentProgram.getAddressFactory().getDefaultAddressSpace()
                    .getAddress(DongleSupport.number(label.get("addr"))));
                String ln = DongleSupport.str(label, "name", "");
                if (lf != null && !ln.isEmpty() && !lf.getName().equals(ln)) {
                    println("LABEL rename " + lf.getEntryPoint() + ": " + lf.getName() + " -> " + ln);
                    lf.setName(ln, SourceType.USER_DEFINED);
                }
            }
        }
        List<List<String>> rows = readCsv(new File(args[0]));
        if (rows.isEmpty() || !rows.get(0).equals(HEADER)) throw new IOException("Invalid CSV header");
        Set<Long> addresses = new HashSet<>();
        Set<String> names = new HashSet<>();
        // Validate the entire input before changing the program.
        for (int i = 1; i < rows.size(); i++) {
            List<String> row = rows.get(i);
            if (row.size() != HEADER.size()) throw new IOException("Invalid CSV row " + (i + 1));
            if (!row.get(0).matches("0[xX][0-9a-fA-F]+")) throw new IOException("Invalid address at row " + (i + 1));
            long address = DongleSupport.number(row.get(0));
            if (!addresses.add(address) || !names.add(row.get(2))) throw new IOException("Duplicate address/name at row " + (i + 1));
            if (!IDENTIFIER.matcher(row.get(2)).matches() || row.get(1).isEmpty() || row.get(5).isEmpty()) {
                throw new IOException("Invalid name/evidence at row " + (i + 1));
            }
            rank(row.get(3));
        }
        // Default thunk names may change when their target is renamed. Give thunks their
        // explicit names first, while still checking each live name against the CSV.
        List<List<String>> pending = new ArrayList<>(rows.subList(1, rows.size()));
        pending.sort(Comparator.comparingInt(row -> row.get(1).startsWith("thunk_") ? 0 : 1));
        int renamed = 0, filtered = 0, protectedCount = 0, mismatch = 0, missing = 0, failed = 0;
        for (List<String> row : pending) {
            monitor.checkCancelled();
            if (rank(row.get(3)) < minimum) { filtered++; continue; }
            long offset = DongleSupport.number(row.get(0));
            Address address = currentProgram.getAddressFactory().getDefaultAddressSpace().getAddress(offset);
            Function function = getFunctionAt(address);
            if (protectedAddresses.contains(offset) ||
                (function != null && protectedNames.contains(function.getName()))) {
                protectedCount++; println("SKIP protected " + address); continue;
            }
            if (function == null) { missing++; println("SKIP no function at " + address); continue; }
            if (!function.getName().equals(row.get(1))) {
                mismatch++;
                println("SKIP name mismatch " + address + ": expected " + row.get(1) + ", found " + function.getName());
                continue;
            }
            if (protectedNames.contains(row.get(2))) {
                protectedCount++; println("SKIP reserved target name " + row.get(2)); continue;
            }
            try {
                function.setName(row.get(2), SourceType.USER_DEFINED);
                String note = "[naming] " + row.get(3) + ": " + row.get(5);
                String old = currentProgram.getListing().getComment(CommentType.PLATE, address);
                if (old == null || !old.contains(note)) currentProgram.getListing().setComment(address, CommentType.PLATE,
                    old == null || old.isEmpty() ? note : old + "\n" + note);
                renamed++;
            } catch (Exception ex) {
                failed++; println("FAIL " + address + " -> " + row.get(2) + ": " + ex.getMessage());
            }
        }
        println("ApplyNames: rows=" + (rows.size() - 1) + " renamed=" + renamed +
            " filtered=" + filtered + " protected=" + protectedCount + " mismatch=" + mismatch +
            " missing=" + missing + " failed=" + failed + " minimum=" + args[1]);
    }
}
