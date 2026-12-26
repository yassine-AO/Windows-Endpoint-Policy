using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;

namespace EndpointCollector;

public static class BatchSender
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        RespectRequiredConstructorParameters = true,
        RespectNullableAnnotations = true
    };

    public static async Task SendOnce(EventQueue queue, CancellationToken cancellation)
    {
        var batch = queue.ReadBatch();
        if (batch.Count == 0) return;
        var token = Environment.GetEnvironmentVariable("ENDPOINT_DEVICE_TOKEN");
        if (string.IsNullOrWhiteSpace(token))
            throw new InvalidOperationException("Set ENDPOINT_DEVICE_TOKEN for this device.");

        using var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseProxy = false })
        {
            Timeout = TimeSpan.FromSeconds(15)
        };
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", token);
        var body = "{\"events\":[" + string.Join(",", batch.Select(item => item.Json)) + "]}";
        using var content = new StringContent(body, Encoding.UTF8, "application/json");
        using var response = await client.PostAsync("http://127.0.0.1:8088/api/v1/events/batch",
                                                    content, cancellation);
        response.EnsureSuccessStatusCode();
        await using var stream = await response.Content.ReadAsStreamAsync(cancellation);
        var receipts = await JsonSerializer.DeserializeAsync<DeliveryReceipt[]>(stream, JsonOptions, cancellation);
        if (receipts is null || receipts.Any(receipt => receipt is null))
            throw new InvalidDataException("Incomplete receipt list.");
        queue.ApplyReceipts(batch, receipts);
        foreach (var group in receipts.GroupBy(receipt => receipt.Status))
            Console.Error.WriteLine($"{group.Key}: {group.Count()}");
    }
}
