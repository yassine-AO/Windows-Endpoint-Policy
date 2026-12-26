using System.Management;

namespace EndpointCollector;

public sealed class ProcessLaunchCollector(CollectorOptions options, Action<LaunchEvent> emit)
{
    public async Task RunAsync(CancellationToken cancellation)
    {
        // Only validated executable basenames can enter this WQL filter.
        var filter = string.Join(" OR ", options.IncludedApplications
            .Distinct(StringComparer.OrdinalIgnoreCase).Select(name => $"ProcessName = '{name}'"));
        using var watcher = new ManagementEventWatcher(
            $"SELECT * FROM Win32_ProcessStartTrace WHERE {filter}");
        var stopped = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var gate = new object();
        bool closing = false;
        watcher.EventArrived += (_, args) =>
        {
            lock (gate)
            {
                if (closing || stopped.Task.IsCompleted) return;
                try
                {
                    using var record = args.NewEvent;
                    var name = (string)record["ProcessName"];
                    if (!options.Includes(name)) return;
                    emit(LaunchEvent.Map(options.DeviceId, name, Convert.ToUInt32(record["ProcessID"]),
                        Convert.ToInt64(record["TIME_CREATED"]), record["Sid"] as byte[]));
                }
                catch (Exception ex) { stopped.TrySetException(ex); }
            }
        };
        watcher.Stopped += (_, args) => stopped.TrySetException(
            new IOException($"WMI subscription ended unexpectedly ({args.Status})."));
        watcher.Start();
        try
        {
            Console.Error.WriteLine($"Ready: {string.Join(", ", options.IncludedApplications)}. Ctrl+C to stop.");
            using var registration = cancellation.Register(() => stopped.TrySetResult());
            await stopped.Task;
        }
        finally
        {
            lock (gate) closing = true;
            watcher.Stop();
        }
    }
}
