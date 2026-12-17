using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using RagWebsite.Server.Models;

namespace RagWebsite.Server.Services.Remote;

// Клиенты сервисов команды (retrieval — участник 1, generation — участник 2).
// Контракты: contracts/retrieval.md и contracts/generation.md.

/// <summary>Сервис не ответил, ответил ошибкой или некорректным JSON.</summary>
public sealed class RemoteServiceException(string message, int? statusCode = null, Exception? inner = null)
    : Exception(message, inner)
{
    public int? StatusCode { get; } = statusCode;
}

// ---------- Retrieval ----------

public sealed record RemoteSearchRequest(string Question, int TopK, string? Method);
public sealed record RemoteChunk(string ChunkId, string DocId, string Text, int Rank, double Score, string? Title, string? Section);
public sealed record RemoteSearchResponse(string Method, List<RemoteChunk> Results, double ElapsedMs);
public sealed record RemoteIndexRequest(string? DataDir);
public sealed record RemoteIssue(string File, string? DocId, string Severity, string Message);
public sealed record RemoteIndexResponse(string Status, int DocumentsIndexed, int ChunksIndexed, double ElapsedSec, List<RemoteIssue>? Issues, string? ErrorMessage);
public sealed record RemoteRetrievalHealth(string Status, string? Engine, bool IndexReady, int DocumentsIndexed, int ChunksIndexed,
    bool IndexingInProgress, List<string>? Methods, string? DefaultMethod, string? Version);

// ---------- Generation ----------

public sealed record RemoteFragment(int Id, string SourceType, string DocId, string? Title, string? Section, string Text, string? Url);
public sealed record RemoteGenerateRequest(string Question, List<RemoteFragment> Fragments, string? Model);
public sealed record RemoteGenerateResponse(string Status, string? Answer, List<int>? Citations, string? Model, string? ErrorMessage, double ElapsedMs);
public sealed record RemoteGenerationHealth(string Status, string? Engine, bool LlmConfigured, string? Model, string? Version);

/// <summary>Общая часть: JSON в snake_case, таймаут на каждый вызов, понятные ошибки.</summary>
public abstract class RemoteServiceClient(HttpClient http, string baseUrl, string serviceName)
{
    private const double HealthTimeoutSec = 2;

    protected static readonly JsonSerializerOptions Json = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = true,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    };

    public string BaseUrl => baseUrl;

    protected async Task<T> SendAsync<T>(HttpMethod method, string path, object? body, double timeoutSec, CancellationToken ct)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct);
        timeout.CancelAfter(TimeSpan.FromSeconds(timeoutSec));
        using var request = new HttpRequestMessage(method, baseUrl + path);
        if (body is not null)
            request.Content = new StringContent(JsonSerializer.Serialize(body, body.GetType(), Json), Encoding.UTF8, "application/json");
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));

        try
        {
            using var response = await http.SendAsync(request, timeout.Token);
            var text = await response.Content.ReadAsStringAsync(timeout.Token);
            if (!response.IsSuccessStatusCode)
                throw new RemoteServiceException($"{serviceName}: HTTP {(int)response.StatusCode}: {ErrorMessage(text)}", (int)response.StatusCode);
            return JsonSerializer.Deserialize<T>(text, Json) ?? throw new RemoteServiceException($"{serviceName}: пустой ответ");
        }
        catch (OperationCanceledException ex) when (!ct.IsCancellationRequested)
        {
            throw new RemoteServiceException($"{serviceName}-сервис не ответил за {timeoutSec} с", null, ex);
        }
        catch (HttpRequestException ex)
        {
            throw new RemoteServiceException($"{serviceName}-сервис недоступен: {ex.InnerException?.Message ?? ex.Message}", null, ex);
        }
        catch (JsonException ex)
        {
            throw new RemoteServiceException($"{serviceName}: некорректный JSON: {ex.Message}", null, ex);
        }
    }

    protected Task<T> HealthAsync<T>(CancellationToken ct) => SendAsync<T>(HttpMethod.Get, "/health", null, HealthTimeoutSec, ct);

    private static string ErrorMessage(string body)
    {
        try
        {
            using var doc = JsonDocument.Parse(body);
            if (doc.RootElement.TryGetProperty("error_message", out var m) && m.ValueKind == JsonValueKind.String) return m.GetString()!;
            if (doc.RootElement.TryGetProperty("detail", out var d)) return d.ToString();
        }
        catch (JsonException) { }
        return body.Length > 300 ? body[..300] + "…" : body;
    }
}

public sealed class RetrievalServiceClient(HttpClient http, RagOptions options)
    : RemoteServiceClient(http, options.RetrievalUrl, "retrieval")
{
    public Task<RemoteSearchResponse> SearchAsync(string question, int topK, string? method, CancellationToken ct) =>
        SendAsync<RemoteSearchResponse>(HttpMethod.Post, "/search", new RemoteSearchRequest(question, topK, method), options.RetrievalTimeoutSec, ct);

    public Task<RemoteIndexResponse> IndexAsync(string? dataDir, CancellationToken ct) =>
        SendAsync<RemoteIndexResponse>(HttpMethod.Post, "/index", new RemoteIndexRequest(dataDir), options.RetrievalIndexTimeoutSec, ct);

    public async Task<ComponentHealth> CheckAsync(CancellationToken ct)
    {
        try
        {
            var h = await HealthAsync<RemoteRetrievalHealth>(ct);
            return new ComponentHealth("ok", BaseUrl, h.Engine, h.Version, h.IndexReady, h.DocumentsIndexed, h.ChunksIndexed,
                h.IndexingInProgress, h.Methods, h.DefaultMethod);
        }
        catch (RemoteServiceException ex)
        {
            return new ComponentHealth("unavailable", BaseUrl, Message: ex.Message);
        }
    }
}

public sealed class GenerationServiceClient(HttpClient http, RagOptions options)
    : RemoteServiceClient(http, options.GenerationUrl, "generation")
{
    public Task<RemoteGenerateResponse> GenerateAsync(string question, List<RemoteFragment> fragments, string? model, CancellationToken ct) =>
        SendAsync<RemoteGenerateResponse>(HttpMethod.Post, "/generate", new RemoteGenerateRequest(question, fragments, model), options.GenerationTimeoutSec, ct);

    public async Task<ComponentHealth> CheckAsync(CancellationToken ct)
    {
        try
        {
            var h = await HealthAsync<RemoteGenerationHealth>(ct);
            return new ComponentHealth("ok", BaseUrl, h.Engine, h.Version, LlmConfigured: h.LlmConfigured, Model: h.Model,
                Message: h.LlmConfigured ? null : "LLM не настроена — экстрактивный режим");
        }
        catch (RemoteServiceException ex)
        {
            return new ComponentHealth("unavailable", BaseUrl, Message: ex.Message);
        }
    }
}
