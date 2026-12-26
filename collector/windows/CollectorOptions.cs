using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

namespace EndpointCollector;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record CollectorOptions(Guid DeviceId, string[] IncludedApplications)
{
    public static CollectorOptions Parse(string json)
    {
        var options = JsonSerializer.Deserialize<CollectorOptions>(json);
        if (options is null || options.DeviceId == Guid.Empty)
            throw new InvalidDataException("Set DeviceId to a nonempty device UUID.");
        if (options.IncludedApplications is not { Length: > 0 and <= 64 } names ||
            names.Any(name => name is null || !Regex.IsMatch(name,
                @"\A[A-Za-z0-9_][A-Za-z0-9_. -]{0,249}\.[Ee][Xx][Ee]\z")))
            throw new InvalidDataException("Provide 1-64 executable names, e.g. notepad.exe.");
        return options;
    }

    public bool Includes(string name) =>
        IncludedApplications.Contains(name, StringComparer.OrdinalIgnoreCase);
}
