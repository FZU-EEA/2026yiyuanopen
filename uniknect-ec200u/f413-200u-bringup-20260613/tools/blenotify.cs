using System;
using System.Collections.Concurrent;
using System.Linq;
using System.Threading;
using Windows.Devices.Bluetooth;
using Windows.Devices.Bluetooth.Advertisement;
using Windows.Devices.Bluetooth.GenericAttributeProfile;
using Windows.Storage.Streams;

// PC <-> 200helmet: scan-by-NAME (no hardcoded address), connect, SUBSCRIBE to
// telemetry notifications (0xFFE1 CCCD), write a light command (0xFFE2), and
// print every live telemetry frame the board pushes.
// usage: blenotify.exe [scanSecs] [listenSecs] [name] [lightframe] [addrOverride]
class Program {
    static ConcurrentDictionary<ulong, short> helmets = new ConcurrentDictionary<ulong, short>();
    static string NAME = "200helmet";
    static int notifyCount = 0;

    static Guid G16(ushort u) { return new Guid(string.Format("0000{0:X4}-0000-1000-8000-00805F9B34FB", u)); }

    static string Stamp() { return DateTime.Now.ToString("HH:mm:ss.fff"); }

    static byte[] BufBytes(IBuffer b) {
        var r = DataReader.FromBuffer(b);
        byte[] d = new byte[b.Length];
        r.ReadBytes(d);
        return d;
    }

    static void OnAdv(BluetoothLEAdvertisementWatcher s, BluetoothLEAdvertisementReceivedEventArgs e) {
        string n = e.Advertisement != null ? e.Advertisement.LocalName : "";
        if (!string.IsNullOrEmpty(n) && n == NAME)
            helmets.AddOrUpdate(e.BluetoothAddress, e.RawSignalStrengthInDBm, delegate (ulong k, short old) { return e.RawSignalStrengthInDBm; });
    }

    static void Main(string[] args) {
        int scanSecs   = args.Length > 0 ? int.Parse(args[0]) : 7;
        int listenSecs = args.Length > 1 ? int.Parse(args[1]) : 14;
        if (args.Length > 2) NAME = args[2];
        string frame   = args.Length > 3 ? args[3] : "210,1,0,0,211";
        ulong forced   = args.Length > 4 ? Convert.ToUInt64(args[4].Replace(":", ""), 16) : 0;

        ulong addr;
        if (forced != 0) {
            addr = forced;
            Console.WriteLine(string.Format("address override = {0:X12}", addr));
        } else {
            Console.WriteLine("=== scan by name '" + NAME + "' for " + scanSecs + "s (no hardcoded address) ===");
            var w = new BluetoothLEAdvertisementWatcher();
            w.ScanningMode = BluetoothLEScanningMode.Active;
            try { w.AllowExtendedAdvertisements = true; } catch {}
            w.Received += OnAdv;
            w.Start();
            Thread.Sleep(scanSecs * 1000);
            w.Stop();
            if (helmets.Count == 0) { Console.WriteLine("RESULT: no '" + NAME + "' advertiser found (board not advertising / radio scan broken -> toggle BT off/on)"); return; }
            Console.WriteLine(NAME + " candidates:");
            foreach (var kv in helmets.OrderByDescending(k => k.Value))
                Console.WriteLine(string.Format("  {0:X12}  rssi={1}", kv.Key, kv.Value));
            addr = helmets.OrderByDescending(k => k.Value).First().Key;   // strongest = nearest = unit under test
            Console.WriteLine(string.Format("-> picking strongest {0:X12}", addr));
        }

        BluetoothLEDevice dev = null;
        foreach (var t in new[] { BluetoothAddressType.Random, BluetoothAddressType.Public, BluetoothAddressType.Unspecified }) {
            try { dev = BluetoothLEDevice.FromBluetoothAddressAsync(addr, t).AsTask().GetAwaiter().GetResult(); } catch (Exception ex) { Console.WriteLine("  open(" + t + ") EXC " + ex.Message); }
            if (dev != null) { Console.WriteLine("device object via " + t); break; }
        }
        if (dev == null) { Console.WriteLine("RESULT: device NULL"); return; }

        GattDeviceServicesResult sr = null;
        for (int a = 1; a <= 4; a++) {
            try { sr = dev.GetGattServicesAsync(BluetoothCacheMode.Uncached).AsTask().GetAwaiter().GetResult(); } catch (Exception ex) { Console.WriteLine("  svc EXC " + ex.Message); }
            if (sr != null && sr.Status == GattCommunicationStatus.Success && sr.Services.Count > 0) break;
            Thread.Sleep(2000);
        }
        if (sr == null || sr.Status != GattCommunicationStatus.Success) { Console.WriteLine("RESULT: GATT connect FAILED"); return; }
        Console.WriteLine("connected, services=" + sr.Services.Count);

        var svc = sr.Services.FirstOrDefault(s => s.Uuid == G16(0xFFE0));
        if (svc == null) { Console.WriteLine("0xFFE0 missing"); return; }
        var cr = svc.GetCharacteristicsAsync(BluetoothCacheMode.Uncached).AsTask().GetAwaiter().GetResult();
        var telem = cr.Characteristics.FirstOrDefault(c => c.Uuid == G16(0xFFE1));
        var light = cr.Characteristics.FirstOrDefault(c => c.Uuid == G16(0xFFE2));
        if (telem == null || light == null) { Console.WriteLine("char 0xFFE1/0xFFE2 missing"); return; }

        // subscribe to notifications FIRST (shrink race vs board's first notify)
        telem.ValueChanged += delegate (GattCharacteristic c, GattValueChangedEventArgs ev) {
            int idx = Interlocked.Increment(ref notifyCount);
            string txt = System.Text.Encoding.UTF8.GetString(BufBytes(ev.CharacteristicValue));
            Console.WriteLine(string.Format("[{0}] NOTIFY #{1} 0xFFE1 = '{2}'", Stamp(), idx, txt));
        };
        GattCommunicationStatus sub = GattCommunicationStatus.ProtocolError;
        try {
            sub = telem.WriteClientCharacteristicConfigurationDescriptorAsync(GattClientCharacteristicConfigurationDescriptorValue.Notify).AsTask().GetAwaiter().GetResult();
        } catch (Exception ex) { Console.WriteLine("subscribe EXC " + ex.Message); }
        Console.WriteLine("subscribe (CCCD=Notify) -> " + sub);

        // baseline read
        try {
            var rr = telem.ReadValueAsync(BluetoothCacheMode.Uncached).AsTask().GetAwaiter().GetResult();
            if (rr.Status == GattCommunicationStatus.Success)
                Console.WriteLine("baseline read 0xFFE1 = '" + System.Text.Encoding.UTF8.GetString(BufBytes(rr.Value)) + "'");
        } catch {}

        // write light command so COM40 cross-confirms which board this is
        try {
            var dw = new DataWriter(); dw.WriteBytes(System.Text.Encoding.UTF8.GetBytes(frame));
            var ws = light.WriteValueWithResultAsync(dw.DetachBuffer(), GattWriteOption.WriteWithResponse).AsTask().GetAwaiter().GetResult();
            Console.WriteLine("WRITE 0xFFE2 '" + frame + "' -> " + ws.Status);
        } catch (Exception ex) { Console.WriteLine("write EXC " + ex.Message); }

        Console.WriteLine("listening " + listenSecs + "s for telemetry notifications ...");
        Thread.Sleep(listenSecs * 1000);

        try { telem.WriteClientCharacteristicConfigurationDescriptorAsync(GattClientCharacteristicConfigurationDescriptorValue.None).AsTask().GetAwaiter().GetResult(); } catch {}
        try { var dw = new DataWriter(); dw.WriteBytes(System.Text.Encoding.UTF8.GetBytes("210,0,0,0,211")); light.WriteValueWithResultAsync(dw.DetachBuffer(), GattWriteOption.WriteWithResponse).AsTask().GetAwaiter().GetResult(); } catch {}
        try { dev.Dispose(); } catch {}
        Console.WriteLine("=== notifications received: " + notifyCount + " ===");
        Console.WriteLine(notifyCount > 0 ? "RESULT: LIVE TELEMETRY OK (real-time frames pushed PC<-200U via NOTIFY)" : "RESULT: subscribed but NO notifications (board notify path not firing)");
    }
}
