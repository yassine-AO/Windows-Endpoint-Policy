using Microsoft.Data.Sqlite;

namespace EndpointCollector;

public sealed record PendingEvent(Guid EventId, string Json);
public sealed record DeliveryReceipt(int Index, Guid? EventId, string Status);

/// <summary>One database per enrolled device. Reading a batch never consumes it.</summary>
public sealed class EventQueue
{
    private readonly string connectionString;
    private readonly Guid deviceId;

    public EventQueue(string folder, Guid deviceId)
    {
        if (deviceId == Guid.Empty) throw new ArgumentException("Device UUID required.");
        this.deviceId = deviceId;
        Directory.CreateDirectory(folder);
        connectionString = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(folder, $"{deviceId:D}.sqlite3"),
            Pooling = false,
            DefaultTimeout = 5
        }.ToString();
        using var connection = Open();
        using var command = connection.CreateCommand();
        command.CommandText = """
            CREATE TABLE IF NOT EXISTS queue (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL UNIQUE,
                body TEXT NOT NULL,
                rejection TEXT CHECK (rejection IN ('invalid', 'wrong_device', 'conflict'))
            );
            CREATE INDEX IF NOT EXISTS pending ON queue(sequence) WHERE rejection IS NULL;
            """;
        command.ExecuteNonQuery();
    }

    private SqliteConnection Open()
    {
        var connection = new SqliteConnection(connectionString);
        try
        {
            connection.Open();
            using var command = connection.CreateCommand();
            command.CommandText = "PRAGMA synchronous = FULL";
            command.ExecuteNonQuery();
            return connection;
        }
        catch
        {
            connection.Dispose();
            throw;
        }
    }

    public string Enqueue(LaunchEvent launch)
    {
        if (launch.DeviceId != deviceId || launch.EventId == Guid.Empty)
            throw new ArgumentException("Invalid device or event ID.");
        var body = launch.ToJson();
        using var connection = Open();
        using var transaction = connection.BeginTransaction();
        using var command = connection.CreateCommand();
        command.Transaction = transaction;
        command.CommandText = """
            INSERT INTO queue (event_id, body) VALUES ($id, $body)
            ON CONFLICT(event_id) DO NOTHING
            """;
        command.Parameters.AddWithValue("$id", launch.EventId.ToString());
        command.Parameters.AddWithValue("$body", body);
        if (command.ExecuteNonQuery() == 0)
        {
            command.CommandText = "SELECT body FROM queue WHERE event_id = $id";
            command.Parameters.RemoveAt("$body");
            if ((string?)command.ExecuteScalar() != body)
                throw new InvalidDataException("Event ID already queued with different content.");
        }
        transaction.Commit();
        return body;
    }

    public List<PendingEvent> ReadBatch(int limit = 100)
    {
        if (limit is < 1 or > 100) throw new ArgumentOutOfRangeException(nameof(limit));
        using var connection = Open();
        using var command = connection.CreateCommand();
        command.CommandText = """
            SELECT event_id, body FROM queue
            WHERE rejection IS NULL ORDER BY sequence LIMIT $limit
            """;
        command.Parameters.AddWithValue("$limit", limit);
        using var reader = command.ExecuteReader();
        var result = new List<PendingEvent>();
        while (reader.Read())
            result.Add(new(Guid.Parse(reader.GetString(0)), reader.GetString(1)));
        return result;
    }

    public (long Pending, long Rejected) Counts()
    {
        using var connection = Open();
        using var command = connection.CreateCommand();
        command.CommandText = "SELECT count(*) - count(rejection), count(rejection) FROM queue";
        using var reader = command.ExecuteReader();
        reader.Read();
        return (reader.GetInt64(0), reader.GetInt64(1));
    }

    public void ApplyReceipts(IReadOnlyList<PendingEvent> batch, IReadOnlyList<DeliveryReceipt> receipts)
    {
        if (batch.Count != receipts.Count || batch.Count is < 1 or > 100)
            throw new InvalidDataException("Expected one receipt per submitted event.");
        using var connection = Open();
        using var transaction = connection.BeginTransaction();
        for (var i = 0; i < batch.Count; i++)
        {
            var item = batch[i];
            var receipt = receipts[i];
            // Invalid records have no parseable UUID. The API identifies them by position.
            if (receipt.Index != i || (receipt.EventId != item.EventId &&
                !(receipt.Status == "invalid" && receipt.EventId is null)))
                throw new InvalidDataException("Receipt does not match the submitted batch.");

            using var command = connection.CreateCommand();
            command.Transaction = transaction;
            const string filter = " WHERE event_id = $id AND body = $body AND rejection IS NULL";
            switch (receipt.Status)
            {
                case "stored":
                case "duplicate":
                    command.CommandText = "DELETE FROM queue" + filter;
                    break;
                case "invalid":
                case "wrong_device":
                case "conflict":
                    command.CommandText = "UPDATE queue SET rejection = $status" + filter;
                    command.Parameters.AddWithValue("$status", receipt.Status);
                    break;
                default:
                    throw new InvalidDataException("Unknown receipt status.");
            }
            command.Parameters.AddWithValue("$id", item.EventId.ToString());
            command.Parameters.AddWithValue("$body", item.Json);
            command.ExecuteNonQuery();
        }
        transaction.Commit();
    }
}
