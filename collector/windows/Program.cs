using System.Management;
using System.Text;
using EndpointCollector;

Console.OutputEncoding = new UTF8Encoding(false);
try
{
    var path = Path.Combine(AppContext.BaseDirectory, "appsettings.json");
    var folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                              "EndpointCollector", "queue");
    bool status = false, send = false;
    using var shutdown = new CancellationTokenSource();
    for (var i = 0; i < args.Length; i++)
    {
        if (args[i] == "--config" && i + 1 < args.Length)
            path = args[++i];
        else if (args[i] == "--queue-dir" && i + 1 < args.Length)
            folder = args[++i];
        else if (args[i] == "--queue-status")
            status = true;
        else if (args[i] == "--send-once")
            send = true;
        else if (args[i] == "--seconds" && i + 1 < args.Length &&
                 int.TryParse(args[++i], out var seconds) && seconds is > 0 and <= 86400)
            shutdown.CancelAfter(TimeSpan.FromSeconds(seconds));
        else
            throw new ArgumentException("Usage: EndpointCollector [--config PATH] [--queue-dir PATH] " +
                                        "[--seconds 1..86400] [--queue-status | --send-once]");
    }

    var options = CollectorOptions.Parse(File.ReadAllText(path));
    if (status && send) throw new ArgumentException("Choose a single queue operation.");
    var queue = new EventQueue(folder, options.DeviceId);
    if (send) await BatchSender.SendOnce(queue, shutdown.Token);
    var counts = queue.Counts();
    Console.Error.WriteLine($"Queue: {counts.Pending} pending, {counts.Rejected} rejected.");
    if (status || send) return 0;
    int count = 0;
    var collector = new ProcessLaunchCollector(options, launch =>
    {
        Console.WriteLine(queue.Enqueue(launch));
        Console.Error.WriteLine($"Captured {++count}: {launch.Payload.ApplicationId} (PID {launch.Payload.ProcessId})");
    });
    ConsoleCancelEventHandler stop = (_, e) => { e.Cancel = true; shutdown.Cancel(); };
    Console.CancelKeyPress += stop;
    try { await collector.RunAsync(shutdown.Token); }
    finally { Console.CancelKeyPress -= stop; }
    Console.Error.WriteLine($"Stopped. Captured {count} events.");
    return 0;
}
catch (Exception ex) when (ex is UnauthorizedAccessException ||
                           ex is ManagementException { ErrorCode: ManagementStatus.AccessDenied } ||
                           ex.HResult == unchecked((int)0x80070005))
{
    Console.Error.WriteLine("Access denied. Check configuration file permissions and WMI access. " +
                            "This PC may require an elevated console.");
    return 1;
}
catch (Exception ex)
{
    Console.Error.WriteLine($"Collector error: {ex.Message}");
    return 1;
}
