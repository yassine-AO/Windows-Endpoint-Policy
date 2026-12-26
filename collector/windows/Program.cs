using System.Management;
using System.Text;
using EndpointCollector;

Console.OutputEncoding = new UTF8Encoding(false);
try
{
    var path = Path.Combine(AppContext.BaseDirectory, "appsettings.json");
    using var shutdown = new CancellationTokenSource();
    for (var i = 0; i < args.Length; i++)
    {
        if (args[i] == "--config" && i + 1 < args.Length)
            path = args[++i];
        else if (args[i] == "--seconds" && i + 1 < args.Length &&
                 int.TryParse(args[++i], out var seconds) && seconds is > 0 and <= 86400)
            shutdown.CancelAfter(TimeSpan.FromSeconds(seconds));
        else
            throw new ArgumentException("Usage: EndpointCollector [--config PATH] [--seconds 1..86400]");
    }

    var options = CollectorOptions.Parse(File.ReadAllText(path));
    int count = 0;
    var collector = new ProcessLaunchCollector(options, launch =>
    {
        Console.WriteLine(launch.ToJson());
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
