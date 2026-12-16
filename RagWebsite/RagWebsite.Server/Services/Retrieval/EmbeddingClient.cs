using System.Text.Json;
using System.Text;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json.Serialization;

namespace RagWebsite.Server.Services.Retrieval;

/// <summary>
/// Клиент OpenAI-совместимого API эмбеддингов (POST {base}/embeddings): OpenAI, Ollama, vLLM, LM Studio и т.п.
/// Векторы нормируются, чтобы косинусная близость считалась скалярным произведением.
/// </summary>
public sealed class EmbeddingClient(HttpClient http, RagOptions options)
{
    private const int BatchSize = 32;

    public bool IsConfigured => options.EmbeddingsConfigured;
    public string? Model => options.EmbeddingsModel;

    public async Task<float[]> EmbedQueryAsync(string text, CancellationToken ct) =>
        (await EmbedBatchAsync([options.EmbeddingsQueryPrefix + text], TimeSpan.FromSeconds(15), ct))[0];

    public async Task<List<float[]>> EmbedDocumentsAsync(IReadOnlyList<string> texts, CancellationToken ct)
    {
        var result = new List<float[]>(texts.Count);
        for (var i = 0; i < texts.Count; i += BatchSize)
        {
            var batch = texts.Skip(i).Take(BatchSize).Select(t => options.EmbeddingsDocPrefix + t).ToList();
            result.AddRange(await EmbedBatchAsync(batch, TimeSpan.FromSeconds(120), ct));
        }
        return result;
    }

    private async Task<float[][]> EmbedBatchAsync(List<string> inputs, TimeSpan timeout, CancellationToken ct)
    {
        if (!IsConfigured) throw new InvalidOperationException("Эмбеддинги не настроены (EMBEDDINGS_MODEL).");

        using var cts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        cts.CancelAfter(timeout);

        using var request = new HttpRequestMessage(HttpMethod.Post, options.EmbeddingsBaseUrl!.TrimEnd('/') + "/embeddings")
        {
            // Тело с Content-Length (без chunked): так его принимают любые шлюзы
            Content = new StringContent(JsonSerializer.Serialize(new EmbeddingRequest(options.EmbeddingsModel!, inputs)), Encoding.UTF8, "application/json"),
        };
        if (!string.IsNullOrEmpty(options.EmbeddingsApiKey))
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", options.EmbeddingsApiKey);

        using var response = await http.SendAsync(request, cts.Token);
        if (!response.IsSuccessStatusCode)
        {
            var body = await response.Content.ReadAsStringAsync(cts.Token);
            throw new HttpRequestException($"Embeddings API: HTTP {(int)response.StatusCode}: {Truncate(body)}");
        }

        var payload = await response.Content.ReadFromJsonAsync<EmbeddingResponse>(cts.Token)
                      ?? throw new InvalidDataException("Embeddings API вернул пустой ответ.");
        var vectors = payload.Data.OrderBy(d => d.Index).Select(d => Normalize(d.Embedding)).ToArray();
        if (vectors.Length != inputs.Count)
            throw new InvalidDataException($"Embeddings API вернул {vectors.Length} векторов вместо {inputs.Count}.");
        return vectors;
    }

    private static float[] Normalize(float[] v)
    {
        var norm = Math.Sqrt(v.Sum(x => (double)x * x));
        if (norm == 0) return v;
        return v.Select(x => (float)(x / norm)).ToArray();
    }

    private static string Truncate(string s) => s.Length > 300 ? s[..300] + "…" : s;

    private sealed record EmbeddingRequest(
        [property: JsonPropertyName("model")] string Model,
        [property: JsonPropertyName("input")] List<string> Input);

    private sealed record EmbeddingResponse([property: JsonPropertyName("data")] List<EmbeddingItem> Data);

    private sealed record EmbeddingItem(
        [property: JsonPropertyName("index")] int Index,
        [property: JsonPropertyName("embedding")] float[] Embedding);
}
