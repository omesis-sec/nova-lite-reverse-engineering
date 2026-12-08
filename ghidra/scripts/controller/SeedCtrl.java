// @category Ctrl
// PostScript before FixSwitchTablesCtrl. Optional arg: output-directory.
import java.io.*;
import java.util.*;
import ghidra.app.script.GhidraScript;
import ghidra.app.cmd.disassemble.DisassembleCommand;
import ghidra.app.util.PseudoDisassembler;
import ghidra.app.util.PseudoInstruction;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.MemoryBlock;

public class SeedCtrl extends GhidraScript {
    private final Set<Address> attempted = new HashSet<>();
    private AddressSet executable = new AddressSet();
    private int created, decoded, skipped, failed, prologues;
    private PrintWriter audit;
    private boolean eligible(Address a) {
        return a != null && (a.getOffset() & 1) == 0 && executable.contains(a);
    }
    private void report(Address a, String reason, String status) {
        if(audit != null) CtrlSupport.row(audit,a,reason,status);
    }
    private void seed(Address a, String reason) throws Exception {
        if(!eligible(a) || !attempted.add(a)) return;
        Listing listing=currentProgram.getListing();
        Instruction containing=listing.getInstructionContaining(a);
        Function owner=getFunctionContaining(a);
        if((containing!=null && !containing.getAddress().equals(a)) ||
           (owner!=null && !owner.getEntryPoint().equals(a)) ||
           listing.getDefinedDataContaining(a)!=null) {
            skipped++;report(a,reason,"existing_instruction_function_or_data");return;
        }
        if(containing==null) {
            DisassembleCommand cmd=new DisassembleCommand(a,executable,true);
            cmd.enableCodeAnalysis(false);cmd.applyTo(currentProgram,monitor);
            if(listing.getInstructionAt(a)!=null)decoded++;
        }
        if(listing.getInstructionAt(a)==null) {failed++;report(a,reason,"decode_failed");return;}
        if(getFunctionAt(a)==null) {
            if(createFunction(a,null)!=null){created++;report(a,reason,"created");}
            else {failed++;report(a,reason,"function_failed");}
        } else report(a,reason,"existing_entry");
    }
    private void collectCalls(Set<Address> targets) {
        InstructionIterator it=currentProgram.getListing().getInstructions(executable,true);
        while(it.hasNext()) {
            Instruction i=it.next();
            if(i.getFlowType().isCall()&&!i.getFlowType().isComputed())
                for(Address a:i.getFlows())if(eligible(a))targets.add(a);
        }
    }
    @Override public void run() throws Exception {
        if(!currentProgram.getLanguageID().toString().equals("pi32v2:LE:32:default"))
            throw new IllegalArgumentException("Expected pi32v2:LE:32:default");
        for(MemoryBlock b:currentProgram.getMemory().getBlocks())
            if(b.isInitialized()&&b.isExecute())executable.add(b.getStart(),b.getEnd());
        if(!eligible(toAddr(CtrlSupport.BASE)))throw new IllegalStateException("Run SetupCtrl first");
        int before=currentProgram.getFunctionManager().getFunctionCount();
        try {
            if(getScriptArgs().length>0){audit=CtrlSupport.writer(new File(getScriptArgs()[0]),"seeds.csv");CtrlSupport.row(audit,"address","reason","status");}
            seed(toAddr(CtrlSupport.BASE),"entry");
            Set<Address> calls=new TreeSet<>();collectCalls(calls);
            // Existing direct calls take priority over raw-pattern guesses.
            for(Address a:calls){monitor.checkCancelled();seed(a,"decoded_direct_call");}
            List<Address> starts=new ArrayList<>();
            PseudoDisassembler pseudo=new PseudoDisassembler(currentProgram);
            AddressIterator scan=executable.getAddresses(true);
            while(scan.hasNext()) {
                Address a=scan.next();if(!eligible(a)||!executable.contains(a.add(1)))continue;
                monitor.checkCancelled();
                int h=currentProgram.getMemory().getShort(a)&0xffff;
                // 10 04: save rets (73); 74 04..7f 04: save rets + r4..rN (369).
                if(h==0x0410 || h>=0x0474&&h<=0x047f)starts.add(a);
                if((h&0xffc0)!=0xea80 && (h&0xe08f)!=0x8001)continue;
                Instruction owner=currentProgram.getListing().getInstructionContaining(a);
                if(owner!=null&&!owner.getAddress().equals(a)||currentProgram.getListing().getDefinedDataContaining(a)!=null)continue;
                try {
                    PseudoInstruction p=pseudo.disassemble(a);
                    if(p!=null && executable.contains(p.getMaxAddress()) && p.getFlowType().isCall()&&!p.getFlowType().isComputed())
                        for(Address t:p.getFlows())if(eligible(t))calls.add(t);
                } catch(ghidra.program.model.lang.UnknownInstructionException |
                        ghidra.program.model.lang.InsufficientBytesException |
                        ghidra.program.model.lang.UnknownContextException ex) { /* Raw data may match a call prefix. */ }
            }
            for(Address a:calls){monitor.checkCancelled();seed(a,"raw_direct_call_candidate");}
            prologues=starts.size();
            for(Address a:starts){monitor.checkCancelled();seed(a,"prologue_candidate");}
            // Fixed point over decoded calls, including copied RAM; ROM has no bytes and is excluded.
            boolean changed;
            do {
                collectCalls(calls);changed=false;
                for(Address a:calls)if(!attempted.contains(a)){monitor.checkCancelled();seed(a,"exposed_direct_call");changed=true;}
            } while(changed);
            println("SeedCtrl: before="+before+" functions="+currentProgram.getFunctionManager().getFunctionCount()+
                " created="+created+" decoded="+decoded+" prologueCandidates="+prologues+
                " directCallCandidates="+calls.size()+" skipped="+skipped+" failed="+failed);
            if(audit!=null&&audit.checkError())throw new IOException("Seed audit write failed");
        } finally {if(audit!=null)audit.close();}
    }
}
