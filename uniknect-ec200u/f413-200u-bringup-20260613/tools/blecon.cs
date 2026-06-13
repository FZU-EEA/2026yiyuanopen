using System;
using System.Linq;
using System.Threading;
using Windows.Devices.Bluetooth;
using Windows.Devices.Bluetooth.GenericAttributeProfile;
using Windows.Storage.Streams;

class Program {
    const ulong HELMET = 0xFEC69CB6049CUL;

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

    static void Main(string[] args) {
        ulong addr = HELMET;
        if (args.Length > 0) addr = Convert.ToUInt64(args[0].Replace(":", ""), 16);
        Console.WriteLine(string.Format("=== connect {0:X12} (no scan, direct) ===", addr));

        BluetoothLEDevice dev = null;
        foreach (var t in new[] { BluetoothAddressType.Random, BluetoothAddressType.Public, BluetoothAddressType.Unspecified }) {
            Console.WriteLine("try address type " + t + " ...");
            dev = Open(addr, t);
            if (dev != null) { Console.WriteLine("  -> got device object (type " + t + ")"); break; }
        }
        if (dev == null) { Console.WriteLine("RESULT: device object NULL for all address types -> not reachable / Windows has no route"); return; }

        Console.WriteLine("device name='" + dev.Name + "' status=" + dev.ConnectionStatus);

        GattDeviceServicesResult sr = null;
        for (int a = 1; a <= 4; a++) {
            Console.WriteLine("GetGattServices attempt " + a + " (forces connect) ...");
            try { sr = dev.GetGattServicesAsync(BluetoothCacheMode.Uncached).AsTask().GetAwaiter().GetResult(); }
            catch (Exception ex) { Console.WriteLine("  EXC: " + ex.Message); }
            if (sr != null) {
                int n = sr.Services != null ? sr.Services.Count : 0;
                Console.WriteLine("  status=" + sr.Status + " services=" + n + " connStatus=" + dev.ConnectionStatus);
                if (sr.Status == GattCommunicationStatus.Success && n > 0) break;
            }
            Thread.Sleep(2500);
        }

        if (sr == null || sr.Status != GattCommunicationStatus.Success || sr.Services.Count == 0) {
            Console.WriteLine("RESULT: GATT connect FAILED (board not radiating / out of range / pairing required)");
            return;
        }

        Console.WriteLine("--- services ---");
        foreach (var s in sr.Services) Console.WriteLine("  " + s.Uuid);

        var svc = sr.Services.FirstOrDefault(s => s.Uuid == G16(0xFFE0));
        if (svc == null) { Console.WriteLine("0xFFE0 not found, but CONNECT OK"); return; }

        var cr = svc.GetCharacteristicsAsync(BluetoothCacheMode.Uncached).AsTask().GetAwaiter().GetResult();
        Console.WriteLine("0xFFE0 chars status=" + cr.Status + " count=" + cr.Characteristics.Count);
        foreach (var ch in cr.Characteristics) {
            Console.WriteLine("  char " + ch.Uuid + " props=" + ch.CharacteristicProperties);
            if (ch.Uuid == G16(0xFFE1)) {
                var rr = ch.ReadValueAsync(BluetoothCacheMode.Uncached).AsTask().GetAwaiter().GetResult();
                if (rr.Status == GattCommunicationStatus.Success) {
                    var reader = DataReader.FromBuffer(rr.Value);
                    byte[] d = new byte[rr.Value.Length];
                    reader.ReadBytes(d);
                    Console.WriteLine("    TELEM(0xFFE1) read = '" + System.Text.Encoding.UTF8.GetString(d) + "'");
                } else Console.WriteLine("    read status=" + rr.Status);
            }
        }
        Console.WriteLine("RESULT: BLE LINK OK (PC connected to helmet, GATT readable)");
    }
}
