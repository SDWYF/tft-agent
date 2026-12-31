using System;
using System.Diagnostics;
class Test {
    [MTAThread] static int Main() {
        try {
            using (var audio = new ProcessLoopback()) {
                audio.Open(Process.GetCurrentProcess().Id);
                audio.Start();
                audio.Stop();
                Console.WriteLine("Process activation + initialize + start/stop OK. No samples read.");
            }
            return 0;
        } catch(Exception e) { Console.Error.WriteLine(e); return 1; }
    }
}
