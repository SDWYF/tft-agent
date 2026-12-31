using System;
using System.Diagnostics;
using System.IO;
using System.Globalization;
using System.Media;
using System.Threading;

static class Program {
    static int Tone(string wav,string id) {
        // Very soft, short, nonmusical calibration pulses in a separate process.
        const int rate=ProcessLoopback.Rate;
        bool include=id=="A";
        int freq=include?997:1931;
        using (var data=new MemoryStream())
        using (var writer=new BinaryWriter(data)){
            Capture.Header(writer,0);
            for(int i=0;i<rate*2;i++){
                double t=i/(double)rate;
                double dt=t-(include?0.39:0.26);
                int len=include?260:660;
                double envelope=Math.Min(1.0,Math.Min(dt, len/1000.0-dt)*120);
                short x=(short)(Math.Max(0.0,envelope)*64*Math.Sin(2*Math.PI*freq*t));
                writer.Write(x); writer.Write(x);
            }
            Capture.Header(writer,rate*2*4); data.Position=0;
            using(var player=new SoundPlayer(data)){
                player.Load();
                var watch=Stopwatch.StartNew();
                while(!File.Exists(wav+".ready") && watch.ElapsedMilliseconds<6000)Thread.Sleep(10);
                if(!File.Exists(wav+".ready"))return 3;
                player.PlaySync();
            }
        }
        if(id=="A"){
            File.WriteAllText(wav+".stop","done",Capture.Utf8);
            Thread.Sleep(400);
        }
        return 0;
    }
    static Process StartTone(string wav,string id){
        var arg="tone-only \""+wav+"\" "+id;
        return Process.Start(new ProcessStartInfo(
            System.Reflection.Assembly.GetExecutingAssembly().Location,arg)
            {UseShellExecute=false,CreateNoWindow=true});
    }
    static void SelfTest(string path){
        string wav=Path.GetFullPath(path);
        if(File.Exists(wav) || File.Exists(wav+".ready") || File.Exists(wav+".stop"))
            throw new IOException("choose a fresh test name");
        using (var a=StartTone(wav,"A"))
        using (var b=StartTone(wav,"B")){
            using(var recording=new Capture(a,wav,wav+".stop",true)) recording.Run();
            if(!a.WaitForExit(5000) || !b.WaitForExit(5000) || a.ExitCode!=0 || b.ExitCode!=0)
                throw new Exception("tone process failed");
        }
    }
    [MTAThread]
    public static int Main(string[] args){
        Thread.CurrentThread.CurrentCulture = CultureInfo.InvariantCulture;
        try{
            if(args.Length==3 && args[0]=="tone-only" && (args[2]=="A"||args[2]=="B"))
                return Tone(args[1],args[2]);
            if(args.Length==2 && args[0]=="selftest"){
                SelfTest(args[1]); return 0;
            }
            if(args.Length!=4 || args[0]!="capture")
                throw new ArgumentException("capture <game_pid> <new.wav> <stop_file> | selftest <new_test.wav>");
            int pid=int.Parse(args[1]);
            if(pid<=0) throw new ArgumentException("positive PID required");
            using (var target=Process.GetProcessById(pid)) using(var recording=new Capture(target,args[2],args[3],false)) recording.Run();
            return 0;
        } catch(Exception e){
            Console.Error.WriteLine("Process capture error: "+e); return 1;
        }
    }
}
