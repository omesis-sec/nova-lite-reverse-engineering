// @category NovaLite
// -postScript RunSteps.java <steps.txt>
// Runs a list of scripts in order inside one headless post-script, so the analyzeHeadless.bat command line stays
// under cmd.exe's 8191-character limit however many naming rounds the pipeline applies. steps.txt holds one step per
// line: the script name, then its arguments, separated by TAB characters (UTF-8; empty arguments are kept).
// A failing step stops the run.
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Arrays;
import java.util.List;
import ghidra.app.script.GhidraScript;

public class RunSteps extends GhidraScript {
    @Override public void run() throws Exception {
        File steps = new File(getScriptArgs()[0]);
        List<String> lines = Files.readAllLines(steps.toPath(), StandardCharsets.UTF_8);
        int n = 0;
        for (String line : lines) {
            if (!line.isEmpty() && line.charAt(0) == '\uFEFF') line = line.substring(1);
            if (line.isBlank() || line.startsWith("#")) continue;
            String[] parts = line.split("\t", -1);
            String name = parts[0];
            String[] args = Arrays.copyOfRange(parts, 1, parts.length);
            n++;
            println("STEP " + n + ": " + name + " " + String.join(" ", args));
            monitor.checkCancelled();
            runScript(name, args);
        }
        println("RunSteps: " + n + " steps done");
    }
}
