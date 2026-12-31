// Standalone game-process capture. The test starts and captures its own tone process only.
using System;
using System.IO;
using System.Diagnostics;
using System.Globalization;
using System.Text;
using System.Runtime.InteropServices;
using System.Threading;
using System.Web.Script.Serialization;

sealed class Capture : IDisposable {
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern Microsoft.Win32.SafeHandles.SafeWaitHandle OpenProcess(uint access, bool inherit, int pid);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool QueryFullProcessImageName(Microsoft.Win32.SafeHandles.SafeWaitHandle h,
        uint flags, StringBuilder path, ref int size);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool GetProcessTimes(Microsoft.Win32.SafeHandles.SafeWaitHandle h,
        out long created, out long exited, out long kernel, out long user);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern uint WaitForSingleObject(Microsoft.Win32.SafeHandles.SafeWaitHandle h, uint millis);
    readonly Microsoft.Win32.SafeHandles.SafeWaitHandle watcher;
    bool Exited {
        get {
            uint result=WaitForSingleObject(watcher,0);
            if (result==0x102)return false;
            if (result==0)return true;
            throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        }
    }
    public void Dispose(){watcher.Dispose();}

    public const string Game = "TFTTencentClient-Win64-Shipping";
    public static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);
    const int Rate=ProcessLoopback.Rate, Align=ProcessLoopback.Align;
    readonly byte[] zero = new byte[Align * Rate];
    byte[] chunk = new byte[Align * Rate];
    readonly Process target;
    readonly string wav, stop, meta, ready;
    readonly bool test;
    BinaryWriter writer;
    long packets, frames, silent, gaps, flagsLost, startupFlags, timestamps, peak, emitted, qpcStart, qpcEnd;
    long firstPacket100ns, lastPacket100ns, estimatedDrop, previousPosition = -1;
    string reason = "", failure = "", startUtc;
    long targetCreationUtc;

    public Capture(Process p,string output,string marker,bool ownTest){
        target=p; test=ownTest;
        wav=Path.GetFullPath(output); stop=Path.GetFullPath(marker);
        meta=wav+".json"; ready=wav+".ready";
        if (!wav.EndsWith(".wav",StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("output filename must end with .wav");
        if (!Directory.Exists(Path.GetDirectoryName(wav)) || !Directory.Exists(Path.GetDirectoryName(stop)))
            throw new DirectoryNotFoundException("create local output and stop directories first");
        if (new Uri(wav).IsUnc || new Uri(stop).IsUnc)
            throw new InvalidOperationException("local paths only");
        foreach(string x in new [] {wav,meta,ready,meta+".new",ready+".new"}){
            if (File.Exists(x) || string.Equals(stop,x,StringComparison.OrdinalIgnoreCase))
                throw new IOException("output path occupied or reserved: "+x);
        }
        if (File.Exists(stop) || Directory.Exists(stop)) throw new IOException("stop marker already exists");
        // Only SYNCHRONIZE and QUERY_LIMITED_INFORMATION. No VM, thread or write access.
        watcher=OpenProcess(0x101000,false,p.Id);
        if(watcher.IsInvalid)throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        int size=32768;
        var image=new StringBuilder(size);
        if(!QueryFullProcessImageName(watcher,0,image,ref size))
            throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        var expected=ownTest?System.Reflection.Assembly.GetExecutingAssembly().Location:Game+".exe";
        var actual=ownTest?image.ToString():Path.GetFileName(image.ToString());
        if(!string.Equals(actual,expected,StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("game process identity mismatch");
        long created,exit,kernel,user;
        if(!GetProcessTimes(watcher,out created,out exit,out kernel,out user))
            throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        targetCreationUtc=DateTime.FromFileTimeUtc(created).Ticks;
        if(Exited) throw new InvalidOperationException("target exited");
    }

    static double Seconds(long ticks){return ticks/(double)Stopwatch.Frequency;}
    static long As100ns(long ticks){return (long)Math.Round(ticks*(10000000.0/Stopwatch.Frequency));}
    public static void Header(BinaryWriter w, int count){
        w.BaseStream.Position=0;
        w.Write(0x46464952); w.Write(36+count); w.Write(0x45564157);
        w.Write(0x20746d66); w.Write(16); w.Write((short)1); w.Write((short)2);
        w.Write(Rate); w.Write(Rate*Align); w.Write((short)Align); w.Write((short)16);
        w.Write(0x61746164); w.Write(count);
        w.BaseStream.Position=44L+count;
    }

    static void Publish(string path,string body){
        string tmp=path+".new";
        using (var fs=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
        using (var sw=new StreamWriter(fs,Utf8)) sw.Write(body);
        if (File.Exists(path)) File.Replace(tmp,path,null); else File.Move(tmp,path);
    }

    void Checkpoint(string phase,bool first){
        Header(writer,checked((int)(frames*Align)));
        writer.Flush();
        long now=qpcEnd==0 ? Stopwatch.GetTimestamp() : qpcEnd;
        string body=new JavaScriptSerializer().Serialize(new {
            status=phase, pid=target.Id, target_name=test?"synthetic-tone":Game+".exe",
            target_created_utc=new DateTime(targetCreationUtc,DateTimeKind.Utc).ToString("o"),
            scope="INCLUDE_TARGET_PROCESS_TREE", start_utc=startUtc, start_qpc=qpcStart,
            qpc_frequency=Stopwatch.Frequency, start_perf_counter=Seconds(qpcStart), end_qpc=qpcEnd,
            wall_seconds=Seconds(now-qpcStart), duration_seconds=frames/(double)Rate,
            frames=frames, pcm_rate=Rate, channels=2, bits=16, packets=packets,
            source_frames=emitted, silent_flag_frames=silent, max_abs_sample=peak,
            discontinuities=flagsLost, initial_discontinuities=startupFlags,
            timestamp_errors=timestamps, position_gap_estimate_frames=estimatedDrop,
            silence_inserted_frames=gaps, first_packet_qpc_100ns=firstPacket100ns,
            last_packet_qpc_100ns=lastPacket100ns, reason=reason, error=failure
        });
        Publish(meta,body);
        if(first)Publish(ready,body);
    }

    void Pad(long count){
        if(count<=0)return;
        while(count>0){
            int n=(int)Math.Min(count,Rate);
            writer.Write(zero,0,n*Align);
            count-=n; frames+=n; gaps+=n;
        }
    }

    void Drain(IAudioCaptureClient capture){
        while(true){
            uint n, flags; ulong pos, qpc; IntPtr ptr;
            ProcessLoopback.Check(capture.GetNextPacketSize(out n),"packet size");
            if(n==0)return;
            ProcessLoopback.Check(capture.GetBuffer(out ptr,out n,out flags,out pos,out qpc),"get buffer");
            if(n==0)return;
            int bytes=checked((int)n*Align);
            try {
                if(chunk.Length<bytes)chunk=new byte[bytes];
                if((flags&2)!=0) { Array.Clear(chunk,0,bytes); silent+=n; }
                else Marshal.Copy(ptr,chunk,0,bytes);
            } finally { ProcessLoopback.Check(capture.ReleaseBuffer(n),"release"); }
            if((flags&1)!=0){
                if(packets==0) startupFlags++; else flagsLost++;
            }
            if((flags&4)!=0)timestamps++;
            if(previousPosition>=0 && (long)pos>previousPosition)estimatedDrop+=(long)pos-previousPosition;
            previousPosition=(long)pos+n;
            long t=(long)qpc;
            if(packets==0)firstPacket100ns=t;
            lastPacket100ns=t;
            long packetStart=(long)Math.Round((t-As100ns(qpcStart))*(Rate/10000000.0));
            // Accept only plausible QPCs in the shared monotonic time domain.
            long maxExpected=(long)(Seconds(Stopwatch.GetTimestamp()-qpcStart)*Rate)+Rate/20;
            if ((flags&4)==0 && packetStart>=0 && packetStart<=maxExpected &&
                packetStart-frames > (packets==0 || (flags&1)!=0 ? Rate/250 : Rate/20))
                Pad(packetStart-frames);
            for(int j=0;j<bytes;j+=2){
                int x=(short)(chunk[j] | (chunk[j+1]<<8)); if(x<0)x=-x;
                if(x>peak)peak=x;
            }
            writer.Write(chunk,0,bytes);
            frames+=n; emitted+=n; packets++;
        }
    }

    public void Run(){
        using(var audio=new ProcessLoopback()){
            audio.Open(target.Id);
            if(Exited || File.Exists(stop))throw new OperationCanceledException("stopped before start");
            using(var fs=new FileStream(wav,FileMode.CreateNew,FileAccess.ReadWrite,FileShare.Read,65536))
            using(writer=new BinaryWriter(fs)){
                Header(writer,0);
                startUtc=DateTime.UtcNow.ToString("o"); qpcStart=Stopwatch.GetTimestamp();
                try{
                    audio.Start();
                    Checkpoint("recording",true);
                    long last=qpcStart;
                    for(;;){
                        audio.Data.WaitOne(20);
                        Drain(audio.Capture);
                        long now=Stopwatch.GetTimestamp();
                        if(File.Exists(stop)){reason="stop_file";break;}
                        if(Exited){reason="target_exit";break;}
                        if(frames*Align>2100000000L){reason="riff_safety_limit";break;}
                        if(test && Seconds(now-qpcStart)>5){reason="test_timeout";break;}
                        if(Seconds(now-last)>=1){
                            Checkpoint("recording",false); last=now;
                        }
                    }
                    qpcEnd=Stopwatch.GetTimestamp();
                    audio.Stop();
                    Drain(audio.Capture);
                }catch(Exception e){
                    failure=e.Message; reason="error"; throw;
                }finally{
                    if(qpcEnd==0)qpcEnd=Stopwatch.GetTimestamp();
                    // A non-rendering app can go silent without delivering WASAPI packets.
                    long elapsed=(long)Math.Round(Seconds(qpcEnd-qpcStart)*Rate);
                    if (elapsed-frames>Rate/100)Pad(elapsed-frames);
                    Checkpoint(failure==""?"closed":"failed",false);
                }
            }
        }
    }
}
