using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

public static class CaptureNative
{
    [DllImport("ole32.dll")]
    public static extern int CoInitializeEx(IntPtr reserved, uint coInit);

    [DllImport("ole32.dll")]
    public static extern void CoUninitialize();

    [DllImport("ole32.dll")]
    public static extern void CoTaskMemFree(IntPtr memory);

    [DllImport("ole32.dll")]
    public static extern int PropVariantClear(ref PropVariant value);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern IntPtr CreateEvent(IntPtr attributes, bool manualReset, bool initialState, string name);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern uint WaitForSingleObject(IntPtr handle, uint milliseconds);

    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool CloseHandle(IntPtr handle);
}

[StructLayout(LayoutKind.Sequential)]
public struct PropertyKey
{
    public Guid formatId;
    public uint propertyId;
}

[StructLayout(LayoutKind.Explicit)]
public struct PropVariant
{
    [FieldOffset(0)] public ushort valueType;
    [FieldOffset(8)] public IntPtr pointerValue;
}

[StructLayout(LayoutKind.Sequential)]
public struct AudioClientProperties
{
    public uint cbSize;
    public int isOffload;
    public int category;
    public int options;
}

[StructLayout(LayoutKind.Sequential)]
public struct WaveFormatEx
{
    public ushort formatTag;
    public ushort channels;
    public uint samplesPerSecond;
    public uint averageBytesPerSecond;
    public ushort blockAlign;
    public ushort bitsPerSample;
    public ushort extraSize;
}

[ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMMDeviceEnumerator
{
    [PreserveSig] int EnumAudioEndpoints(int dataFlow, int stateMask, out IMMDeviceCollection devices);
    [PreserveSig] int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint);
}

[ComImport, Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387B5E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMMDeviceCollection
{
    [PreserveSig] int GetCount(out uint count);
    [PreserveSig] int Item(uint index, out IMMDevice device);
}

[ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMMDevice
{
    [PreserveSig] int Activate(ref Guid interfaceId, uint classContext, IntPtr activationParams,
        [MarshalAs(UnmanagedType.IUnknown)] out object instance);
    [PreserveSig] int OpenPropertyStore(uint access, out IPropertyStore store);
    [PreserveSig] int GetId([MarshalAs(UnmanagedType.LPWStr)] out string id);
}

[ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IPropertyStore
{
    [PreserveSig] int GetCount(out uint count);
    [PreserveSig] int GetAt(uint index, out PropertyKey key);
    [PreserveSig] int GetValue(ref PropertyKey key, out PropVariant value);
}

[ComImport, Guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAudioClient
{
    [PreserveSig] int Initialize(int shareMode, uint streamFlags, long bufferDuration, long periodicity,
        IntPtr format, IntPtr sessionGuid);
    [PreserveSig] int GetBufferSize(out uint frames);
    [PreserveSig] int GetStreamLatency(out long latency);
    [PreserveSig] int GetCurrentPadding(out uint frames);
    [PreserveSig] int IsFormatSupported(int shareMode, IntPtr format, out IntPtr closestMatch);
    [PreserveSig] int GetMixFormat(out IntPtr format);
    [PreserveSig] int GetDevicePeriod(out long defaultPeriod, out long minimumPeriod);
    [PreserveSig] int Start();
    [PreserveSig] int Stop();
    [PreserveSig] int Reset();
    [PreserveSig] int SetEventHandle(IntPtr handle);
    [PreserveSig] int GetService(ref Guid interfaceId,
        [MarshalAs(UnmanagedType.IUnknown)] out object service);
}

[ComImport, Guid("726778CD-F60A-4EDA-82DE-E47610CD78AA"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAudioClient2
{
    [PreserveSig] int Initialize(int shareMode, uint streamFlags, long bufferDuration, long periodicity,
        IntPtr format, IntPtr sessionGuid);
    [PreserveSig] int GetBufferSize(out uint frames);
    [PreserveSig] int GetStreamLatency(out long latency);
    [PreserveSig] int GetCurrentPadding(out uint frames);
    [PreserveSig] int IsFormatSupported(int shareMode, IntPtr format, out IntPtr closestMatch);
    [PreserveSig] int GetMixFormat(out IntPtr format);
    [PreserveSig] int GetDevicePeriod(out long defaultPeriod, out long minimumPeriod);
    [PreserveSig] int Start();
    [PreserveSig] int Stop();
    [PreserveSig] int Reset();
    [PreserveSig] int SetEventHandle(IntPtr handle);
    [PreserveSig] int GetService(ref Guid interfaceId,
        [MarshalAs(UnmanagedType.IUnknown)] out object service);
    [PreserveSig] int IsOffloadCapable(int category, out int offloadCapable);
    [PreserveSig] int SetClientProperties(ref AudioClientProperties properties);
    [PreserveSig] int GetBufferSizeLimits(IntPtr format, int eventDriven, out long minDuration, out long maxDuration);
}

[ComImport, Guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAudioCaptureClient
{
    [PreserveSig] int GetBuffer(out IntPtr data, out uint frames, out uint flags,
        out ulong devicePosition, out ulong qpcPosition);
    [PreserveSig] int ReleaseBuffer(uint frames);
    [PreserveSig] int GetNextPacketSize(out uint frames);
}

[ComImport, Guid("F4AE25B5-AAA3-437D-B6B3-DBBE2D0E9549"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAcousticEchoCancellationControl
{
    [PreserveSig] int SetEchoCancellationRenderEndpoint([MarshalAs(UnmanagedType.LPWStr)] string endpointId);
}

[StructLayout(LayoutKind.Sequential)]
public struct AudioEffect
{
    public Guid id;
    public int canSetState;
    public int state;
}

[ComImport, Guid("4460B3AE-4B44-4527-8676-7548A8ACD260"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAudioEffectsManager
{
    [PreserveSig] int RegisterAudioEffectsChangedNotificationCallback(IntPtr client);
    [PreserveSig] int UnregisterAudioEffectsChangedNotificationCallback(IntPtr client);
    [PreserveSig] int GetAudioEffects(out IntPtr effects, out uint count);
}

public static class CaptureProgram
{
    private const int DeviceStateActive = 1;
    private const int RenderFlow = 0;
    private const int CaptureFlow = 1;
    private const int ConsoleRole = 0;
    private const int ClassContextAll = 23;
    private const int AudioCategoryCommunications = 3;
    private const int SharedMode = 0;
    private const uint EventCallback = 0x00040000;
    private const uint BufferSilent = 0x2;
    private static readonly Guid ClsidEnumerator = new Guid("BCDE0395-E52F-467C-8E3D-C4579291692E");
    private static readonly Guid AecEffectId = new Guid("6f64adbe-8211-11e2-8c70-2c27d7f001fa");
    private static readonly Guid SubtypeFloat = new Guid("00000003-0000-0010-8000-00aa00389b71");

    private static string Hr(int value) { return "0x" + value.ToString("X8"); }

    private static string ReadName(IMMDevice device)
    {
        IPropertyStore store;
        if (device.OpenPropertyStore(0, out store) != 0) return "";
        try
        {
            var key = new PropertyKey { formatId = new Guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), propertyId = 14 };
            PropVariant value;
            if (store.GetValue(ref key, out value) != 0) return "";
            try
            {
                if (value.valueType == 31 && value.pointerValue != IntPtr.Zero) return Marshal.PtrToStringUni(value.pointerValue) ?? "";
                return "";
            }
            finally { CaptureNative.PropVariantClear(ref value); }
        }
        finally { Marshal.ReleaseComObject(store); }
    }

    private static IMMDevice Resolve(IMMDeviceEnumerator enumerator, int flow, string requested, string kind)
    {
        IMMDeviceCollection collection;
        int hr = enumerator.EnumAudioEndpoints(flow, DeviceStateActive, out collection);
        if (hr != 0) throw new InvalidOperationException("EnumAudioEndpoints " + Hr(hr));
        var matches = new List<IMMDevice>();
        var exact = new List<IMMDevice>();
        try
        {
            uint count;
            collection.GetCount(out count);
            for (uint index = 0; index < count; index++)
            {
                IMMDevice device;
                if (collection.Item(index, out device) != 0) continue;
                string name = ReadName(device);
                if (string.Equals(name, requested, StringComparison.OrdinalIgnoreCase)) exact.Add(device);
                else if (name.IndexOf(requested, StringComparison.OrdinalIgnoreCase) >= 0) matches.Add(device);
            }
        }
        finally { Marshal.ReleaseComObject(collection); }
        var chosen = exact.Count > 0 ? exact : matches;
        if (chosen.Count != 1) throw new InvalidOperationException(kind + " endpoint matched " + chosen.Count + " devices");
        return chosen[0];
    }

    private static bool IsAecActive(IAudioClient2 client)
    {
        Guid iidEffects = typeof(IAudioEffectsManager).GUID;
        object effectsObject;
        int hr = client.GetService(ref iidEffects, out effectsObject);
        if (hr != 0) return false;
        try
        {
            var manager = (IAudioEffectsManager)effectsObject;
            IntPtr effects;
            uint count;
            hr = manager.GetAudioEffects(out effects, out count);
            if (hr != 0) return false;
            try
            {
                int size = Marshal.SizeOf(typeof(AudioEffect));
                for (int index = 0; index < count; index++)
                {
                    var effect = (AudioEffect)Marshal.PtrToStructure(
                        IntPtr.Add(effects, index * size), typeof(AudioEffect));
                    if (effect.id == AecEffectId && effect.state == 1) return true;
                }
                return false;
            }
            finally { CaptureNative.CoTaskMemFree(effects); }
        }
        finally { Marshal.ReleaseComObject(effectsObject); }
    }

    private static bool IsFloatFormat(WaveFormatEx wave, IntPtr format)
    {
        if (wave.formatTag == 3) return true;
        if (wave.formatTag != 0xFFFE) return false;
        byte[] guidBytes = new byte[16];
        Marshal.Copy(IntPtr.Add(format, 24), guidBytes, 0, 16);
        return new Guid(guidBytes) == SubtypeFloat;
    }

    public static int Main(string[] args)
    {
        string input = "";
        string output = "";
        double seconds = 0;
        bool raw = false;
        for (int index = 0; index < args.Length; index++)
        {
            if (args[index] == "--input" && index + 1 < args.Length) input = args[++index];
            else if (args[index] == "--output" && index + 1 < args.Length) output = args[++index];
            else if (args[index] == "--seconds" && index + 1 < args.Length) double.TryParse(args[++index], NumberStyles.Float, CultureInfo.InvariantCulture, out seconds);
            else if (args[index] == "--raw") raw = true;
        }
        if (input.Length == 0 || output.Length == 0 || seconds <= 0)
        {
            Console.Error.WriteLine("usage: --input <name> --output <name> --seconds <duration>");
            return 2;
        }
        if (IntPtr.Size != 8)
        {
            Console.Error.WriteLine("unsupported_architecture");
            return 2;
        }
        int init = CaptureNative.CoInitializeEx(IntPtr.Zero, 0);
        bool uninitialise = init == 0 || init == 1;
        IntPtr eventHandle = IntPtr.Zero;
        object clientObject = null;
        try
        {
            Type type = Type.GetTypeFromCLSID(ClsidEnumerator);
            var enumerator = (IMMDeviceEnumerator)Activator.CreateInstance(type);
            IMMDevice capture = Resolve(enumerator, CaptureFlow, input, "capture");
            IMMDevice render = Resolve(enumerator, RenderFlow, output, "render");
            string renderId;
            if (render.GetId(out renderId) != 0) throw new InvalidOperationException("render id unavailable");
            Guid iidClient2 = typeof(IAudioClient2).GUID;
            clientObject = null;
            int hr = capture.Activate(ref iidClient2, ClassContextAll, IntPtr.Zero, out clientObject);
            if (hr != 0) throw new InvalidOperationException("Activate " + Hr(hr));
            var client = (IAudioClient2)clientObject;
            var props = new AudioClientProperties
            {
                cbSize = (uint)Marshal.SizeOf(typeof(AudioClientProperties)),
                isOffload = 0,
                category = AudioCategoryCommunications,
                options = raw ? 1 : 0
            };
            hr = client.SetClientProperties(ref props);
            if (hr != 0) throw new InvalidOperationException("SetClientProperties " + Hr(hr));
            IntPtr format;
            hr = client.GetMixFormat(out format);
            if (hr != 0) throw new InvalidOperationException("GetMixFormat " + Hr(hr));
            WaveFormatEx wave = (WaveFormatEx)Marshal.PtrToStructure(format, typeof(WaveFormatEx));
            bool isFloat = IsFloatFormat(wave, format);
            hr = client.Initialize(SharedMode, EventCallback, 10000000, 0, format, IntPtr.Zero);
            CaptureNative.CoTaskMemFree(format);
            if (hr != 0) throw new InvalidOperationException("Initialize " + Hr(hr));
            eventHandle = CaptureNative.CreateEvent(IntPtr.Zero, false, false, null);
            if (eventHandle == IntPtr.Zero || eventHandle == new IntPtr(-1)) throw new InvalidOperationException("CreateEvent failed");
            hr = client.SetEventHandle(eventHandle);
            if (hr != 0) throw new InvalidOperationException("SetEventHandle " + Hr(hr));
            if (!raw)
            {
                Guid iidControl = typeof(IAcousticEchoCancellationControl).GUID;
                object controlObject;
                hr = client.GetService(ref iidControl, out controlObject);
                if (hr != 0) throw new InvalidOperationException("AcousticEchoCancellationControl unavailable " + Hr(hr));
                var control = (IAcousticEchoCancellationControl)controlObject;
                hr = control.SetEchoCancellationRenderEndpoint(renderId);
                Marshal.ReleaseComObject(controlObject);
                if (hr != 0) throw new InvalidOperationException("SetEchoCancellationRenderEndpoint " + Hr(hr));
                if (!IsAecActive(client)) throw new InvalidOperationException("acoustic echo cancellation effect is not active");
            }
            Guid iidCapture = typeof(IAudioCaptureClient).GUID;
            object captureObject;
            hr = client.GetService(ref iidCapture, out captureObject);
            if (hr != 0) throw new InvalidOperationException("IAudioCaptureClient " + Hr(hr));
            var captureClient = (IAudioCaptureClient)captureObject;
            hr = client.Start();
            if (hr != 0) throw new InvalidOperationException("Start " + Hr(hr));
            Console.Error.WriteLine("capture_raw=" + (raw ? "yes" : "no"));
            Console.Error.WriteLine("capture_rate=" + wave.samplesPerSecond);
            Console.Error.WriteLine("capture_channels=" + wave.channels);
            Console.Error.WriteLine("capture_bits=" + wave.bitsPerSample);
            Console.Error.WriteLine("capture_float=" + (isFloat ? "yes" : "no"));
            Console.Error.WriteLine("capture_block_align=" + wave.blockAlign);
            Console.Error.WriteLine("capture_started=yes");
            Console.Error.Flush();
            Stream stdout = Console.OpenStandardOutput();
            var clock = Stopwatch.StartNew();
            while (clock.Elapsed.TotalSeconds < seconds)
            {
                uint wait = CaptureNative.WaitForSingleObject(eventHandle, 200);
                if (wait != 0 && wait != 258) break;
                while (true)
                {
                    uint packet;
                    hr = captureClient.GetNextPacketSize(out packet);
                    if (hr != 0 || packet == 0) break;
                    IntPtr data;
                    uint frames;
                    uint flags;
                    ulong devicePosition;
                    ulong qpcPosition;
                    hr = captureClient.GetBuffer(out data, out frames, out flags, out devicePosition, out qpcPosition);
                    if (hr != 0) throw new InvalidOperationException("GetBuffer " + Hr(hr));
                    try
                    {
                        if (frames > 0)
                        {
                            byte[] outputBytes = new byte[frames * 4];
                            if ((flags & BufferSilent) == 0)
                            {
                                int bytesPerSample = wave.bitsPerSample / 8;
                                int frameBytes = wave.blockAlign;
                                byte[] rawBytes = new byte[(int)(frames * frameBytes)];
                                Marshal.Copy(data, rawBytes, 0, rawBytes.Length);
                                for (int frame = 0; frame < frames; frame++)
                                {
                                    float sum = 0;
                                    int frameOffset = frame * frameBytes;
                                    for (int channel = 0; channel < wave.channels; channel++)
                                    {
                                        int offset = frameOffset + channel * bytesPerSample;
                                        if (isFloat)
                                        {
                                            sum += BitConverter.ToSingle(rawBytes, offset);
                                        }
                                        else if (wave.bitsPerSample == 16)
                                        {
                                            sum += BitConverter.ToInt16(rawBytes, offset) / 32768f;
                                        }
                                        else if (wave.bitsPerSample == 32)
                                        {
                                            sum += BitConverter.ToInt32(rawBytes, offset) / 2147483648f;
                                        }
                                        else
                                        {
                                            throw new InvalidOperationException("unsupported PCM sample width " + wave.bitsPerSample);
                                        }
                                    }
                                    float mono = sum / wave.channels;
                                    Buffer.BlockCopy(BitConverter.GetBytes(mono), 0, outputBytes, frame * 4, 4);
                                }
                            }
                            stdout.Write(outputBytes, 0, outputBytes.Length);
                            stdout.Flush();
                        }
                    }
                    finally { captureClient.ReleaseBuffer(frames); }
                }
            }
            client.Stop();
            Console.Error.WriteLine("capture_stopped=yes");
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("capture_error=" + error.Message);
            return 1;
        }
        finally
        {
            if (eventHandle != IntPtr.Zero && eventHandle != new IntPtr(-1)) CaptureNative.CloseHandle(eventHandle);
            if (clientObject != null) Marshal.ReleaseComObject(clientObject);
            if (uninitialise) CaptureNative.CoUninitialize();
        }
    }
}
