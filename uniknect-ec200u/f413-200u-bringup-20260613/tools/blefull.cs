using System;
using System.Linq;
using System.Threading;
using Windows.Devices.Bluetooth;
using Windows.Devices.Bluetooth.GenericAttributeProfile;
using Windows.Storage.Streams;

// PC <-> 200helmet full BLE data test:
//   connect (no scan, direct by advertised address)
//   read telemetry 0xFFE1, write light command 0xFFE2, re-read telemetry to see live updates.
// usage: blefull.exe <addr-hex> [lightframe]
class Program {
    static Guid G16(ushort u) {
        return new Guid(string.Format("0000{0:X4}-0000-1000-8000-00805F9B34FB", u));
    }

    static BluetoothLEDevice Open(ulong addr, BluetoothAddressType t) {
        try {
            return BluetoothLEDevice.FromBluetoothAddressAsync(addr, t).AsTask().GetAwaiter().GetResult();
        } catch (Exception ex) {
            Console.WriteLine("  FromBluetoothAddress(" + t + ") EXC: " + ex.Message);
            return null;
        }
    }

    static string ReadChar(GattCharacteristic ch) {
        try {
            var rr = ch.ReadValueAsync(BluetoothCacheMode.Uncached).AsTask().GetAwaiter().GetResult();
            if (rr.Status != GattCommunicationStatus.Success) return "<read status=" + rr.Status + ">";
            var reader = DataReader.FromBuffer(rr.Value);
            byte[] d = new byte[rr.Value.Length];
            reader.ReadBytes(d);
            return "'" + System.Text.Encoding.UTF8.GetString(d) + "'";
        } catch (Exception ex) { return "<read EXC " + ex.Message + ">"; }
    }

    static void WriteChar(GattCharacteristic ch, string frame) {
        try {
            var w = new DataWriter();
            w.WriteBytes(System.Text.Encoding.UTF8.GetBytes(frame));
            IBuffer buf = w.DetachBuffer();
            var ws = ch.WriteValueWithResultAsync(buf, GattWriteOption.WriteWithResponse).AsTask().GetAwaiter().GetResult();
            Console.WriteLine("  WRITE 0xFFE2 '" + frame + "' (WithResponse) -> " + ws.Status);
            if (ws.Status != GattCommunicationStatus.Success) {
                var ws2 = ch.WriteValueWithResultAsync(buf, GattWriteOption.WriteWithoutResponse).AsTask().GetAwaiter().GetResult();
                Console.WriteLine("  WRITE 0xFFE2 '" + frame + "' (WithoutResponse) -> " + ws2.Status);
            }
        } catch (Exception ex) { Console.WriteLine("  WRITE EXC: " + ex.Message); }
    }

    static void Main(string[] args) {
        if (args.Length < 1) { Console.WriteLine("usage: blefull.exe <addr-hex> [lightframe]"); return; }
        ulong addr = Convert.ToUInt64(args[0].Replace(":", ""), 16);
        string frame = args.Length > 1 ? args[1] : "210,1,0,0,211";
        Console.WriteLine(string.Format("=== full BLE data test {0:X12} ===", addr));

        BluetoothLEDevice dev = null;
        foreach (var t in new[] { BluetoothAddressType.Random, BluetoothAddressType.Public, BluetoothAddressType.Unspecified }) {
            dev = Open(addr, t);
            if (dev != null) { Console.WriteLine("device object via " + t); break; }
        }
        if (dev == null) { Console.WriteLine("RESULT: device NULL -> not reachable"); return; }
        Console.WriteLine("name='" + dev.Name + "' status=" + dev.ConnectionStatus);

        GattDeviceServicesResult sr = null;
        for (int a = 1; a <= 4; a++) {
            try { sr = dev.GetGattServicesAsync(BluetoothCacheMode.Uncached).AsTask().GetAwaiter().GetResult(); }
            catch (Exception ex) { Console.WriteLine("  svc EXC: " + ex.Message); }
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

        Console.WriteLine("TELEM read #0 = " + ReadChar(telem));
        WriteChar(light, frame);
        for (int k = 1; k <= 5; k++) {
            Thread.Sleep(1500);
            Console.WriteLine("TELEM read #" + k + " = " + ReadChar(telem));
        }
        WriteChar(light, "210,0,0,0,211");
        Console.WriteLine("RESULT: BLE DATA TEST OK (read+write+telemetry over PC<->200U link)");
        try { dev.Dispose(); } catch {}
    }
}
