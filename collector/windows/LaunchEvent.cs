using System.Globalization;
using System.Security.Principal;
using System.Text.Json;

namespace EndpointCollector;

public sealed record Actor(string Sid, string? Username);
public sealed record LaunchPayload(string ApplicationId, uint ProcessId);

public sealed record LaunchEvent(Guid EventId, Guid DeviceId, string OccurredAt,
                                 Actor? Actor, LaunchPayload Payload)
{
    public int SchemaVersion => 1;
    public string EventType => "application_launch";
    public string Source => "windows_collector";

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower
    };

    public string ToJson() => JsonSerializer.Serialize(this, JsonOptions);

    public static LaunchEvent Map(Guid device, string name, uint pid, long fileTime, byte[]? sid)
    {
        if (pid == 0 || fileTime <= 0 || string.IsNullOrWhiteSpace(name))
            throw new InvalidDataException("Missing process name, ID or event time.");
        var occurred = DateTime.FromFileTimeUtc(fileTime).ToString("O", CultureInfo.InvariantCulture);
        return new(Guid.NewGuid(), device, occurred, Resolve(sid), new(name, pid));
    }

    private static Actor? Resolve(byte[]? value)
    {
        if (value is not { Length: > 0 }) return null;
        SecurityIdentifier sid;
        try { sid = new SecurityIdentifier(value, 0); }
        catch (ArgumentException) { return null; }

        try { return new(sid.Value, sid.Translate(typeof(NTAccount)).Value); }
        catch (SystemException ex) when (ex is IdentityNotMappedException or
            System.Security.SecurityException or UnauthorizedAccessException or
            System.ComponentModel.Win32Exception)
        {
            return new(sid.Value, null);
        }
    }
}
