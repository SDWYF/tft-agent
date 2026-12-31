// x64, .NET Framework 4. No endpoint capture interfaces are declared in this program.
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Threading;

[ComImport, Guid("72A22D78-CDE4-431D-B8CC-843A71199B6D"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IActivateOperation {
    [PreserveSig] int GetActivateResult(out int result, out IntPtr client);
}

[ComVisible(true), Guid("41D949AB-9862-444A-80F6-C261334DA5EB"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IActivateCallback {
    [PreserveSig] int ActivateCompleted(IActivateOperation op);
}

[ComVisible(true), Guid("94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAgileObject {}

[ComVisible(true), ClassInterface(ClassInterfaceType.None)]
public sealed class Activation : IActivateCallback, IAgileObject {
    public readonly ManualResetEvent Done = new ManualResetEvent(false);
    public int Hr = -1;
    public IntPtr Client;
    public int ActivateCompleted(IActivateOperation op) {
        try {
            int result;
            Hr = op.GetActivateResult(out result, out Client);
            if (Hr >= 0) Hr = result;
        } catch(Exception e) { Hr = Marshal.GetHRForException(e); }
        finally { Done.Set(); }
        return 0;
    }
}

[StructLayout(LayoutKind.Sequential, Pack=2)]
public struct Pcm {
    public ushort format, channels;
    public uint rate, bytesPerSec;
    public ushort align, bits, extra;
}

[ComImport, Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioClient {
    [PreserveSig] int Initialize(int mode, uint flags, long duration, long period, ref Pcm format, IntPtr session);
    [PreserveSig] int GetBufferSize(out uint value);
    [PreserveSig] int GetStreamLatency(out long value);
    [PreserveSig] int GetCurrentPadding(out uint value);
    [PreserveSig] int IsFormatSupported(int mode, IntPtr format, IntPtr closest);
    [PreserveSig] int GetMixFormat(out IntPtr format);
    [PreserveSig] int GetDevicePeriod(out long a, out long b);
    [PreserveSig] int Start();
    [PreserveSig] int Stop();
    [PreserveSig] int Reset();
    [PreserveSig] int SetEventHandle(IntPtr handle);
    [PreserveSig] int GetService(ref Guid id, out IntPtr service);
}

[ComImport, Guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioCaptureClient {
    [PreserveSig] int GetBuffer(out IntPtr samples, out uint frames, out uint flags, out ulong pos, out ulong qpc);
    [PreserveSig] int ReleaseBuffer(uint frames);
    [PreserveSig] int GetNextPacketSize(out uint frames);
}

sealed class ProcessLoopback : IDisposable {
    // PROPVARIANT VT_BLOB. x64 BLOB data pointer is aligned on an 8-byte boundary.
    [StructLayout(LayoutKind.Explicit, Size=24)]
    struct Variant {
        [FieldOffset(0)] public ushort vt;
        [FieldOffset(8)] public uint count;
        [FieldOffset(16)] public IntPtr data;
    }
    [DllImport("Mmdevapi.dll", ExactSpelling=true, CharSet=CharSet.Unicode)]
    static extern int ActivateAudioInterfaceAsync(
        string device, ref Guid iid, ref Variant variant, IActivateCallback callback, out IntPtr op);

    public const int Rate = 48000, Align = 4;
    public readonly AutoResetEvent Data = new AutoResetEvent(false);
    public IAudioCaptureClient Capture;
    IAudioClient client;
    bool started;

    public static void Check(int result, string where) {
        if (result < 0) throw new COMException(where + " 0x" + result.ToString("X8"), result);
    }

    public void Open(int pid) {
        if (pid <= 0 || IntPtr.Size != 8) throw new ArgumentException("expected x64 and a positive PID");
        int[] activation = { 1, pid, 0 }; // PROCESS_LOOPBACK + INCLUDE_TARGET_PROCESS_TREE only
        var pinned = GCHandle.Alloc(activation, GCHandleType.Pinned);
        var v = new Variant {vt=65, count=12, data=pinned.AddrOfPinnedObject()};
        var cb = new Activation();
        var iid = typeof(IAudioClient).GUID;
        IntPtr op = IntPtr.Zero;
        try {
            Check(ActivateAudioInterfaceAsync(@"VAD\Process_Loopback",ref iid,ref v,cb,out op), "activate");
            if (!cb.Done.WaitOne(7000)) throw new TimeoutException("process activation timeout");
            Check(cb.Hr, "process activation result");
            if (cb.Client == IntPtr.Zero) throw new InvalidOperationException("no process client");
            client = (IAudioClient)Marshal.GetObjectForIUnknown(cb.Client);
        } finally {
            if (cb.Client != IntPtr.Zero) Marshal.Release(cb.Client);
            if (op != IntPtr.Zero) Marshal.Release(op);
            pinned.Free();
            GC.KeepAlive(cb);
        }
        var format = new Pcm {format=1, channels=2, rate=Rate, bytesPerSec=Rate*Align, align=Align, bits=16};
        Check(client.Initialize(0,0x80060000,0,0,ref format,IntPtr.Zero),"initialize");
        Check(client.SetEventHandle(Data.SafeWaitHandle.DangerousGetHandle()),"set event");
        Guid captureIID = typeof(IAudioCaptureClient).GUID;
        IntPtr capture;
        Check(client.GetService(ref captureIID, out capture),"get capture service");
        try { Capture = (IAudioCaptureClient)Marshal.GetObjectForIUnknown(capture); }
        finally { Marshal.Release(capture); }
    }
    public void Start() { Check(client.Start(),"start"); started=true; }
    public void Stop() { if (started) { started=false; Check(client.Stop(),"stop"); } }
    public void Dispose() {
        if (started) client.Stop();
        if (Capture!=null) Marshal.FinalReleaseComObject(Capture);
        if (client!=null) Marshal.FinalReleaseComObject(client);
        Data.Dispose();
    }
}
