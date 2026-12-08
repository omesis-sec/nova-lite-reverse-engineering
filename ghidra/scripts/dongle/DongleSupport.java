// Shared helper for the dongle scripts. No third-party JSON dependency.
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.*;
import ghidra.program.model.address.*;
import ghidra.program.model.data.StringDataInstance;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;

public final class DongleSupport {
    public static final long BASE = 0x01e00120L;
    private DongleSupport() {}
    public static long number(Object x) {
        if (x instanceof Number) return ((Number)x).longValue();
        String s = String.valueOf(x);
        return s.startsWith("0x") || s.startsWith("0X") ? Long.parseUnsignedLong(s.substring(2),16) : Long.parseLong(s);
    }
    public static String hex(long x) { return String.format("0x%08X",x); }
    public static String csv(Object x) { return "\"" + String.valueOf(x == null ? "" : x).replace("\"","\"\"") + "\""; }
    public static void row(PrintWriter w, Object... xs) {
        for (int i=0;i<xs.length;i++) { if(i>0)w.print(','); w.print(csv(xs[i])); } w.println();
    }
    public static PrintWriter writer(File dir, String name) throws IOException {
        Files.createDirectories(dir.toPath());
        return new PrintWriter(Files.newBufferedWriter(new File(dir,name).toPath(),StandardCharsets.UTF_8));
    }
    public static Object json(File file) throws IOException {
        return new Json(Files.readString(file.toPath(),StandardCharsets.UTF_8)).parse();
    }
    @SuppressWarnings("unchecked") public static Map<String,Object> object(Object x) { return (Map<String,Object>)x; }
    @SuppressWarnings("unchecked") public static List<Object> array(Object x) { return (List<Object>)x; }
    public static String str(Map<String,Object> m,String k,String fallback) { Object v=m.get(k); return v==null?fallback:String.valueOf(v); }
    public static String string(Data d) {
        if (!(d.getValue() instanceof String)) return null;
        return StringDataInstance.getStringDataInstance(d).getStringValue();
    }
    // Includes references into the middle of a defined string, not just its first byte.
    public static SortedSet<String> referringFunctions(Program p, Data d) {
        SortedSet<String> out = new TreeSet<>();
        AddressIterator destinations = p.getReferenceManager().getReferenceDestinationIterator(new AddressSet(d.getMinAddress(),d.getMaxAddress()),true);
        while(destinations.hasNext()) {
            ReferenceIterator refs=p.getReferenceManager().getReferencesTo(destinations.next());
            while(refs.hasNext()) {
                Function f=p.getFunctionManager().getFunctionContaining(refs.next().getFromAddress());
                if(f!=null)out.add(hex(f.getEntryPoint().getOffset())+":"+f.getName());
            }
        }
        return out;
    }
    private static final class Json {
        private final String s; private int i;
        Json(String s) { this.s=s.startsWith("\ufeff")?s.substring(1):s; }
        Object parse() { Object x=value(); ws(); if(i!=s.length())throw bad("trailing input"); return x; }
        RuntimeException bad(String msg) { return new IllegalArgumentException("JSON at "+i+": "+msg); }
        void ws() { while(i<s.length() && Character.isWhitespace(s.charAt(i)))i++; }
        boolean eat(char c) { ws(); if(i<s.length()&&s.charAt(i)==c){i++;return true;}return false; }
        void need(char c) { if(!eat(c))throw bad("expected "+c); }
        Object value() {
            ws(); if(i>=s.length())throw bad("unexpected EOF"); char c=s.charAt(i);
            if(c=='"')return quoted();
            if(c=='{') { i++; Map<String,Object> m=new LinkedHashMap<>(); if(eat('}'))return m; do { ws(); String k=quoted();need(':');if(m.containsKey(k))throw bad("duplicate key");m.put(k,value()); }while(eat(','));need('}');return m; }
            if(c=='[') { i++; List<Object> a=new ArrayList<>();if(eat(']'))return a;do{a.add(value());}while(eat(','));need(']');return a; }
            for(String literal:new String[]{"true","false","null"})if(s.startsWith(literal,i)){i+=literal.length();return literal.equals("null")?null:literal.equals("true");}
            int start=i;while(i<s.length()&&"-+0123456789.eE".indexOf(s.charAt(i))>=0)i++;
            if(start==i)throw bad("invalid value");String n=s.substring(start,i);
            if(n.contains(".")||n.contains("e")||n.contains("E"))return Double.valueOf(n);
            return Long.valueOf(n);
        }
        String quoted() {
            ws(); if(i>=s.length()||s.charAt(i++)!='"')throw bad("expected string");StringBuilder b=new StringBuilder();
            while(i<s.length()) {
                char c=s.charAt(i++);if(c=='"')return b.toString();if(c<32)throw bad("control character");
                if(c!='\\'){b.append(c);continue;}if(i>=s.length())throw bad("escape EOF");c=s.charAt(i++);
                switch(c){case '"':case '\\':case '/':b.append(c);break;case 'b':b.append('\b');break;case 'f':b.append('\f');break;case 'n':b.append('\n');break;case 'r':b.append('\r');break;case 't':b.append('\t');break;
                case 'u':if(i+4>s.length())throw bad("unicode EOF");b.append((char)Integer.parseInt(s.substring(i,i+4),16));i+=4;break;default:throw bad("escape");}
            } throw bad("unterminated string");
        }
    }
}
