// @category Dongle
// -postScript NameFromLogs.java [output-directory] [config-directory]
// Applies only an unambiguous explicit function name to a DEFAULT symbol.
import java.io.*;
import java.util.*;
import java.util.regex.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;

public class NameFromLogs extends GhidraScript {
    private static final Pattern EXPLICIT=Pattern.compile("(?:\\b(?:func_name|function|__func__)\\s*[:=]\\s*([A-Za-z_][A-Za-z0-9_]{3,79})\\b|\\b([A-Za-z_][A-Za-z0-9_]{3,79})\\s*\\(\\))");
    private static final Pattern LOGNAME=Pattern.compile("^\\[(?:Info|Debug|Error|Warn)\\]:\\s*((?:GATT_CLIENT|GATT_SERVER|HCI_|L2CAP_)[A-Za-z0-9_]{3,70})(?:\\s|$)");
    private static final Pattern MODULE=Pattern.compile("\\[([A-Z][A-Z0-9_-]{2,24})\\]");
    private static class Proposal { Function f; SortedSet<String> names=new TreeSet<>();List<String[]> evidence=new ArrayList<>(); }
    private String snake(String s) { return s.replaceAll("([a-z0-9])([A-Z])","$1_$2").replaceAll("[^A-Za-z0-9_]","_").replaceAll("_+","_").toLowerCase(Locale.ROOT); }
    @Override public void run() throws Exception {
        String[] args=getScriptArgs();File config=args.length>1?new File(args[1]):new File(getSourceFile().getAbsolutePath()).getParentFile().getParentFile();
        File out=args.length>0?new File(args[0]):new File(config,"out_dongle");
        Set<Long> protectedAddresses=new HashSet<>();
        for(Object obj:DongleSupport.array(DongleSupport.json(new File(config,"labels.json"))))protectedAddresses.add(DongleSupport.number(DongleSupport.object(obj).get("addr")));
        Map<Address,Proposal> proposals=new TreeMap<>();DataIterator it=currentProgram.getListing().getDefinedData(true);
        while(it.hasNext()) {
            monitor.checkCancelled();Data d=it.next();String s=DongleSupport.string(d);if(s==null)continue;
            String clean=s.replaceAll("\u001b\\[[0-9;]*m","").trim();
            Matcher explicit=EXPLICIT.matcher(clean), log=LOGNAME.matcher(clean), module=MODULE.matcher(clean);
            String candidate=null,rule=null;
            if(explicit.find()){candidate="log_"+snake(explicit.group(1)!=null?explicit.group(1):explicit.group(2));rule="explicit_function";}
            else if(log.find()){candidate="log_"+snake(log.group(1));rule="explicit_gatt_or_protocol";}
            else if(module.find()){candidate=snake(module.group(1));rule="module_only_proposal";}
            if(candidate==null)continue;
            AddressIterator destinations=currentProgram.getReferenceManager().getReferenceDestinationIterator(new AddressSet(d.getMinAddress(),d.getMaxAddress()),true);
            Set<Address> seen=new HashSet<>();
            while(destinations.hasNext()) {
                ReferenceIterator refs=currentProgram.getReferenceManager().getReferencesTo(destinations.next());
                while(refs.hasNext()) {
                    Reference ref=refs.next();Function f=getFunctionContaining(ref.getFromAddress());
                    if(f==null||!seen.add(f.getEntryPoint()))continue;
                    if(protectedAddresses.contains(f.getEntryPoint().getOffset())||f.getSymbol().getSource()!=SourceType.DEFAULT||!f.getName().startsWith("FUN_"))continue;
                    Proposal p=proposals.computeIfAbsent(f.getEntryPoint(),k->new Proposal());p.f=f;
                    String proposed=candidate+"_"+Long.toHexString(f.getEntryPoint().getOffset());
                    if(!rule.equals("module_only_proposal"))p.names.add(proposed);
                    p.evidence.add(new String[]{proposed,rule,DongleSupport.hex(d.getMinAddress().getOffset()),DongleSupport.hex(ref.getFromAddress().getOffset()),s});
                }
            }
        }
        try(PrintWriter csv=DongleSupport.writer(out,"names_from_logs.csv")) {
            DongleSupport.row(csv,"function_addr","old_name","proposed_name","status","rule","string_addr","xref_addr","string");
            for(Proposal p:proposals.values()) {
                monitor.checkCancelled();String old=p.f.getName(),applied=null,error=null;
                if(p.names.size()==1){applied=p.names.first();try{p.f.setName(applied,SourceType.ANALYSIS);}catch(Exception ex){error=ex.getMessage();applied=null;}}
                for(String[] ev:p.evidence)DongleSupport.row(csv,DongleSupport.hex(p.f.getEntryPoint().getOffset()),old,ev[0],error!=null?"rename_error: "+error:ev[0].equals(applied)?"applied":p.names.size()>1?"ambiguous_proposal":"proposal_only",ev[1],ev[2],ev[3],ev[4]);
            }
            if(csv.checkError())throw new IOException("CSV output write failed");
        }
        println("Log naming complete; module-only matches remain proposals. Protected and non-default symbols preserved.");
    }
}
