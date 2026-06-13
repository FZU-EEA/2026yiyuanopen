using System;
using System.Collections.Concurrent;
using System.Threading;
using Windows.Devices.Bluetooth.Advertisement;

class Program {
    static ConcurrentDictionary<ulong, string> seen = new ConcurrentDictionary<ulong, string>();
    const ulong HELMET = 0xFEC69CB6049CUL;

    static void Main(string[] args) {
        int secs = 18;
        if (args.Length > 0) int.TryParse(args[0], out secs);
        var w = new BluetoothLEAdvertisementWatcher();
        w.ScanningMode = BluetoothLEScanningMode.Active;
        try { w.AllowExtendedAdvertisements = true; Console.WriteLine("extended adv: enabled"); }
        catch (Exception ex) { Console.WriteLine("extended adv unavailable: " + ex.Message); }
        w.Received += OnReceived;
        w.Stopped += delegate(BluetoothLEAdvertisementWatcher s, BluetoothLEAdvertisementWatcherStoppedEventArgs e) {
            Console.WriteLine("STOPPED error=" + e.Error);
        };
        Console.WriteLine("watcher starting, scan " + secs + "s ...");
        w.Start();
        for (int i = 0; i < secs; i++) {
            Thread.Sleep(1000);
            Console.WriteLine(string.Format("t+{0,2}s status={1} seen={2}", i + 1, w.Status, seen.Count));
        }
        w.Stop();
        Console.WriteLine("=== total unique BLE devices: " + seen.Count + " ===");
        foreach (var kv in seen)
            Console.WriteLine(string.Format("{0:X12}  {1}", kv.Key, kv.Value));
    }

    static void OnReceived(BluetoothLEAdvertisementWatcher sender, BluetoothLEAdvertisementReceivedEventArgs e) {
        string name = e.Advertisement != null ? e.Advertisement.LocalName : "";
        string info = string.Format("rssi={0} name=\"{1}\" type={2}", e.RawSignalStrengthInDBm, name, e.AdvertisementType);
        bool isNew = !seen.ContainsKey(e.BluetoothAddress);
        seen.AddOrUpdate(e.BluetoothAddress, info, delegate(ulong k, string old) { return old; });
        if (isNew)
            Console.WriteLine(string.Format("seen {0:X12}  {1}", e.BluetoothAddress, info));
        if ((name != null && name.Contains("200helmet")) || e.BluetoothAddress == HELMET)
            Console.WriteLine(string.Format(">>> HELMET {0:X12} {1}", e.BluetoothAddress, info));
    }
}
