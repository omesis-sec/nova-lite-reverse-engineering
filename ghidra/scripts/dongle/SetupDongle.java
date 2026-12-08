// @category Dongle
// Run as -preScript SetupDongle.java <config-directory> [app.bin]
import java.io.*;
import java.nio.file.Files;
import java.security.MessageDigest;
import java.util.*;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.mem.*;
import ghidra.program.model.symbol.*;

public class SetupDongle extends GhidraScript {
    private Address addr(long v) { return currentProgram.getAddressFactory().getDefaultAddressSpace().getAddress(v); }
    @Override public void run() throws Exception {
        if(currentProgram==null)throw new IllegalStateException("No program");
        if(!currentProgram.getLanguageID().toString().equals("q32s:LE:32:default"))throw new IllegalStateException("Expected q32s:LE:32:default");
        String[] args=getScriptArgs();
        File config=args.length>0?new File(args[0]):new File(getSourceFile().getAbsolutePath()).getParentFile().getParentFile();
        File app=args.length>1?new File(args[1]):new File(config,"app.bin").getCanonicalFile();
        Map<String,Object> map=DongleSupport.object(DongleSupport.json(new File(config,"memory_map.json")));
        long base=DongleSupport.number(map.get("base"));
        byte[] bytes=Files.readAllBytes(app.toPath());
        if(bytes.length!=DongleSupport.number(map.get("appbin_size")))throw new IOException("app.bin size mismatch");
        String hash=HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
        if(!hash.equalsIgnoreCase(String.valueOf(map.get("appbin_sha256"))))throw new IOException("app.bin SHA-256 mismatch");
        // Compare the imported bytes before changing the program database.
        byte[] imported=new byte[bytes.length];
        if(currentProgram.getMemory().getBytes(addr(base),imported)!=bytes.length||!Arrays.equals(bytes,imported))throw new IOException("Imported bytes/base do not match app.bin");
        for(Object obj:DongleSupport.array(map.get("blocks"))) {
            monitor.checkCancelled(); Map<String,Object> b=DongleSupport.object(obj);
            long start=DongleSupport.number(b.get("start")), size=DongleSupport.number(b.get("size"));
            if(size<=0||size>Integer.MAX_VALUE)throw new IOException("Invalid block size");
            Address a=addr(start), end=a.addNoWrap(size-1);
            Memory mem=currentProgram.getMemory();MemoryBlock block=mem.getBlock(a);
            if(block!=null) {
                if(!block.contains(end))throw new IOException("Block overlaps multiple existing ranges: "+b.get("name"));
                if(!block.getStart().equals(a)){mem.split(block,a);block=mem.getBlock(a);}
                if(!block.getEnd().equals(end))mem.split(block,end.addNoWrap(1));
            } else {
                Object off=b.get("init_from_appbin_offset");
                if(off!=null) {
                    long o=DongleSupport.number(off);
                    if(o<0||o+size>bytes.length)throw new IOException("Copy outside app.bin");
                    block=mem.createInitializedBlock(String.valueOf(b.get("name")),a,new ByteArrayInputStream(bytes,(int)o,(int)size),size,monitor,false);
                } else if(Boolean.TRUE.equals(b.get("zero_fill"))) {
                    block=mem.createInitializedBlock(String.valueOf(b.get("name")),a,size,(byte)0,monitor,false);
                } else block=mem.createUninitializedBlock(String.valueOf(b.get("name")),a,size,false);
            }
            block.setName(String.valueOf(b.get("name")));
            String perm=String.valueOf(b.get("perm"));
            block.setRead(perm.contains("r"));block.setWrite(perm.contains("w"));block.setExecute(perm.contains("x"));
            block.setVolatile(Boolean.TRUE.equals(b.get("volatile")));
            block.setComment(DongleSupport.str(b,"comment","")+" | confidence="+DongleSupport.str(b,"confidence","unspecified")+" | evidence="+String.valueOf(b.get("evidence_offsets")));
            println("Block "+block.getName()+" "+a+".."+end);
        }
        for(Object obj:DongleSupport.array(DongleSupport.json(new File(config,"labels.json")))) {
            monitor.checkCancelled();Map<String,Object> l=DongleSupport.object(obj);
            Address a=addr(DongleSupport.number(l.get("addr")));String name=String.valueOf(l.get("name"));
            String kind=DongleSupport.str(l,"kind","label");
            createLabel(a,name,true,SourceType.USER_DEFINED);
            setPlateComment(a,DongleSupport.str(l,"comment","")+" | confidence="+DongleSupport.str(l,"confidence","unspecified")+" | evidence="+String.valueOf(l.get("evidence_offsets")));
            if(kind.equals("function")) {
                MemoryBlock block=currentProgram.getMemory().getBlock(a);
                if(block==null||!block.isInitialized()||!block.isExecute())throw new IOException("Function outside initialized executable block: "+name);
                Function f=getFunctionAt(a);
                if(f==null) { disassemble(a); f=createFunction(a,name); }
                if(f==null)throw new IOException("Could not create function "+name+" at "+a);
                f.setName(name,SourceType.USER_DEFINED);
            }
        }
        currentProgram.getSymbolTable().addExternalEntryPoint(addr(base));
        println("Setup finished; original RAM source bytes are retained in non-executable flash blocks.");
    }
}
