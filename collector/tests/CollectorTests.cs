using System.Text.Json;
using EndpointCollector;
using Xunit;

public class CollectorTests
{
    private static readonly Guid Device = Guid.NewGuid();

    [Fact]
    public void FilterMatchesWholeNamesIgnoringCase()
    {
        var config = CollectorOptions.Parse(JsonSerializer.Serialize(new
        {
            DeviceId = Device, IncludedApplications = new[] { "notepad.exe", "CalculatorApp.exe" }
        }));
        Assert.True(config.Includes("Notepad.exe"));
        Assert.True(config.Includes("calculatorapp.EXE"));
        Assert.False(config.Includes("other-notepad.exe"));
        Assert.False(config.Includes("whoami.exe"));
    }

    [Theory]
    [InlineData("")]
    [InlineData("*.exe")]
    [InlineData("a' OR 'a.exe")]
    [InlineData("C:\\tools\\app.exe")]
    public void RejectsInvalidNames(string name)
    {
        var config = JsonSerializer.Serialize(new { DeviceId = Device, IncludedApplications = new[] { name } });
        Assert.Throws<InvalidDataException>(() => CollectorOptions.Parse(config));
    }

    [Fact]
    public void MissingIdentityPreservesTimeAndDistinctStarts()
    {
        var at = new DateTime(2026, 12, 26, 10, 0, 0, DateTimeKind.Utc).AddTicks(1234567);
        var launch = LaunchEvent.Map(Device, "Notepad.exe", 123, at.ToFileTimeUtc(), null);
        using var json = JsonDocument.Parse(launch.ToJson());
        var root = json.RootElement;
        Assert.Equal(JsonValueKind.Null, root.GetProperty("actor").ValueKind);
        Assert.Equal("2026-12-26T10:00:00.1234567Z", root.GetProperty("occurred_at").GetString());
        Assert.Equal(123, root.GetProperty("payload").GetProperty("process_id").GetInt32());
        Assert.Equal(Device, root.GetProperty("device_id").GetGuid());
        Assert.NotEqual(launch.EventId, LaunchEvent.Map(Device, "Notepad.exe", 124, at.ToFileTimeUtc(), null).EventId);
    }

    [Fact]
    public void InvalidPidIsRejected()
    {
        Assert.Throws<InvalidDataException>(() => LaunchEvent.Map(Device, "app.exe", 0, 123, null));
    }
}
