// @category Dongle
// -postScript ExportDecomp.java <output-directory> [timeout-seconds, default 60]
import java.io.*;
import java.util.*;
import ghidra.app.decompiler.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.symbol.*;

public class ExportDecomp extends GhidraScript {
    private String functionList(Set<Function> fs) {
        List<Function> list=new ArrayList<>(fs);list.sort(Comparator.comparing(Function::getEntryPoint));
        List<String> out=new ArrayList<>();for(Function f:list)out.add(DongleSupport.hex(f.getEntryPoint().getOffset())+":"+f.getName());return String.join(";",out);
    }
    // Drops two warnings that carry no information: the sleigh of a multi-register push/pop always has a dead branch
    // ("Removing unreachable block" at that push/pop), and the applied prototypes name no calling convention.
    private static final java.util.regex.Pattern DEAD = java.util.regex.Pattern.compile("/\\* WARNING: Removing unreachable block \\(ram,0x([0-9a-f]+)\\) \\*/\\r?\\n");
    private String tidy(String text) {
        java.util.regex.Matcher m = DEAD.matcher(text);
        StringBuilder b = new StringBuilder();
        while (m.find()) {
            Instruction i = currentProgram.getListing().getInstructionContaining(toAddr(Long.parseLong(m.group(1), 16)));
            String s = i == null ? "" : i.toString();
            boolean stack = s.contains("[--sp]") || s.contains("[sp++]");
            m.appendReplacement(b, stack ? "" : java.util.regex.Matcher.quoteReplacement(m.group()));
        }
        return m.appendTail(b).toString().replaceAll("/\\* WARNING: Unknown calling convention -- yet parameter storage is locked \\*/\\r?\\n", "");
    }
    @Override public void run() throws Exception {
        String[] args=getScriptArgs();if(args.length<1)throw new IllegalArgumentException("Output directory required");
        File out=new File(args[0]);int timeout=args.length>1?Integer.parseInt(args[1]):60;
        if(timeout<1)throw new IllegalArgumentException("Timeout must be positive");
        DecompInterface decomp=new DecompInterface();
        DecompileOptions options=new DecompileOptions();options.grabFromProgram(currentProgram);decomp.setOptions(options);
        decomp.toggleCCode(true);decomp.toggleSyntaxTree(false);decomp.setSimplificationStyle("decompile");
        try(PrintWriter c=DongleSupport.writer(out,"decomp_all.c");PrintWriter csv=DongleSupport.writer(out,"functions.csv");PrintWriter errors=DongleSupport.writer(out,"decomp_errors.txt");PrintWriter strings=DongleSupport.writer(out,"strings_xrefs.csv")) {
            if(!decomp.openProgram(currentProgram))throw new IOException("Decompiler openProgram: "+decomp.getLastMessage());
            c.println("/* Ghidra decompilation, not recovered original source; flash base 0x01E00120. */");
            c.println("/* offset = entry - flash base, signed for RAM/external functions; size = body bytes. */");
            DongleSupport.row(csv,"addr","offset","name","size","callers","callees","decompile_ok");
            DongleSupport.row(strings,"string","addr","functions");
            int total=0,failed=0;
            FunctionIterator it=currentProgram.getFunctionManager().getFunctions(true);
            while(it.hasNext()) {
                monitor.checkCancelled();Function f=it.next();monitor.setMessage("Decompiling "+f.getEntryPoint()+" "+f.getName());long address=f.getEntryPoint().getOffset(), offset=address-DongleSupport.BASE;
                Set<Function> callers=f.getCallingFunctions(monitor), callees=f.getCalledFunctions(monitor);
                String off=offset<0?"-0x"+Long.toHexString(-offset):DongleSupport.hex(offset);
                String header="addr="+DongleSupport.hex(address)+" offset="+off+" size="+f.getBody().getNumAddresses()+" name="+f.getName()+" callers="+callers.size();
                c.println("\n/* "+header.replace("*/","* /")+" */");
                boolean ok=false;String error="";
                try {
                    DecompileResults r=decomp.decompileFunction(f,timeout,monitor);
                    ok=r!=null&&r.decompileCompleted()&&r.getDecompiledFunction()!=null;
                    if(ok)c.println(tidy(r.getDecompiledFunction().getC()));else error=r==null?"null result":r.getErrorMessage();
                } catch(Exception ex) { monitor.checkCancelled();error=ex.getClass().getSimpleName()+": "+ex.getMessage(); }
                if(!ok){
                    // A dead/hung decompiler process makes every later call fail too: restart it.
                    decomp.dispose();decomp=new DecompInterface();decomp.setOptions(options);
                    decomp.toggleCCode(true);decomp.toggleSyntaxTree(false);decomp.setSimplificationStyle("decompile");
                    if(!decomp.openProgram(currentProgram))throw new IOException("Decompiler reopen: "+decomp.getLastMessage());
                }
                if(!ok){failed++;errors.println(header+"\n"+(error.isEmpty()?"No decompiled C returned":error)+"\n");c.println("/* DECOMPILATION FAILED: see decomp_errors.txt */");}
                DongleSupport.row(csv,DongleSupport.hex(address),off,f.getName(),f.getBody().getNumAddresses(),callers.size(),callees.size(),ok);
                c.flush();csv.flush();errors.flush();total++;
            }
            DataIterator data=currentProgram.getListing().getDefinedData(true);
            while(data.hasNext()) {
                monitor.checkCancelled();Data d=data.next();String s=DongleSupport.string(d);
                if(s!=null)DongleSupport.row(strings,s,DongleSupport.hex(d.getMinAddress().getOffset()),String.join(";",DongleSupport.referringFunctions(currentProgram,d)));
            }
            errors.println("Functions attempted="+total+" failed="+failed);
            // PrintWriter otherwise suppresses filesystem write errors.
            for(PrintWriter w:new PrintWriter[]{c,csv,errors,strings})if(w.checkError())throw new IOException("Output write failed");
            println("Exported "+total+" functions; "+failed+" failures. Xrefs cover defined strings and existing references, including offcuts.");
        } finally { decomp.dispose(); }
    }
}
