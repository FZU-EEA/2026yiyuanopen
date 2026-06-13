using System;
using System.Collections.Concurrent;
using System.Threading;
using Windows.Devices.Bluetooth;
using Windows.Devices.Enumeration;
using Windows.Foundation;

class Program {
    static ConcurrentDictionary<string, string> seen = new ConcurrentDictionary<string, string>();

    static void Main(string[] args) {
        int secs = 15;
        if (args.Length > 0) int.TryParse(args[0], out secs);
        string sel = BluetoothLEDevice.GetDeviceSelectorFromPairingState(false);
        var dw = DeviceInformation.CreateWatcher(sel, null, DeviceInformationKind.AssociationEndpoint);

        dw.Added += new TypedEventHandler<DeviceWatcher, DeviceInformation>(delegate (DeviceWatcher s, DeviceInformation di) {
            if (seen.TryAdd(di.Id, di.Name)) {
                string nm = string.IsNullOrEmpty(di.Name) ? "(no name)" : di.Name;
                Console.WriteLine("ADDED '" + nm + "'  id=" + di.Id);
            }
        });
        dw.EnumerationCompleted += new TypedEventHandler<DeviceWatcher, object>(delegate (DeviceWatcher s, object e) {
            Console.WriteLine("(initial enumeration completed)");
        });

        dw.Start();
        Console.WriteLine("DeviceWatcher (BLE assoc endpoints, GUI-style) scan " + secs + "s ... status=" + dw.Status);
        Thread.Sleep(secs * 1000);
        try { dw.Stop(); } catch {}
        Console.WriteLine("=== total BLE association endpoints discovered: " + seen.Count + " ===");
        foreach (var kv in seen)
            Console.WriteLine("  '" + (string.IsNullOrEmpty(kv.Value) ? "(no name)" : kv.Value) + "'");
    }
}
