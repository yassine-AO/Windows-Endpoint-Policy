using EndpointCollector;
using Xunit;

public sealed class QueueTests : IDisposable
{
    private readonly DirectoryInfo folder = Directory.CreateTempSubdirectory("queue-test-");
    private readonly Guid device = Guid.NewGuid();
    private EventQueue Open() => new(folder.FullName, device);
    private LaunchEvent Event(uint pid = 7) =>
        LaunchEvent.Map(device, "Notepad.exe", pid, DateTime.UtcNow.ToFileTimeUtc(), null);

    public void Dispose() => folder.Delete(recursive: true);

    [Fact]
    public void LostResponsePreservesExactBatchUntilDuplicateAcknowledged()
    {
        var queue = Open();
        var first = Event();
        var json = queue.Enqueue(first);
        queue.Enqueue(first);
        var batch = queue.ReadBatch();
        Assert.Equal(json, Assert.Single(batch).Json);
        var restarted = Open();
        Assert.Equal(batch, restarted.ReadBatch());
        restarted.ApplyReceipts(batch, [new(0, first.EventId, "duplicate")]);
        Assert.Empty(Open().ReadBatch());
    }

    [Fact]
    public void BatchIsFifoBoundedAndScopedToDevice()
    {
        var queue = Open();
        var first = Event();
        queue.Enqueue(first);
        for (uint i = 1; i <= 100; i++) queue.Enqueue(Event(i));
        Assert.Equal(100, queue.ReadBatch().Count);
        Assert.Equal(first.EventId, Assert.Single(queue.ReadBatch(1)).EventId);
        Assert.Throws<ArgumentOutOfRangeException>(() => queue.ReadBatch(101));
        var other = new EventQueue(folder.FullName, Guid.NewGuid());
        Assert.Empty(other.ReadBatch());
        Assert.Throws<ArgumentException>(() => other.Enqueue(first));
        Assert.Throws<InvalidDataException>(() => queue.Enqueue(first with { Actor = new Actor("S-1-5-18", null) }));
        Assert.Equal(101L, queue.Counts().Pending);
    }

    [Fact]
    public void MixedReceiptsQuarantineOnlyRejectedRows()
    {
        var queue = Open();
        for (uint i = 1; i <= 6; i++) queue.Enqueue(Event(i));
        var batch = queue.ReadBatch(5);
        queue.ApplyReceipts(batch, [
            new(0, batch[0].EventId, "stored"), new(1, batch[1].EventId, "duplicate"),
            new(2, null, "invalid"), new(3, batch[3].EventId, "wrong_device"),
            new(4, batch[4].EventId, "conflict")]);
        Assert.Equal((1L, 3L), Open().Counts());
        Assert.Single(queue.ReadBatch());
    }

    [Theory]
    [InlineData("missing")]
    [InlineData("unknown")]
    [InlineData("wrong_id")]
    [InlineData("wrong_index")]
    public void BadResponseRollsBackEntireBatch(string fault)
    {
        var queue = Open();
        queue.Enqueue(Event());
        queue.Enqueue(Event());
        var batch = queue.ReadBatch();
        var receipts = new List<DeliveryReceipt> { new(0, batch[0].EventId, "stored") };
        if (fault != "missing")
            receipts.Add(new(fault == "wrong_index" ? 0 : 1,
                             fault == "wrong_id" ? Guid.NewGuid() : batch[1].EventId,
                             fault == "unknown" ? "retry" : "stored"));
        Assert.Throws<InvalidDataException>(() => queue.ApplyReceipts(batch, receipts));
        Assert.Equal(batch, Open().ReadBatch());
    }
}
