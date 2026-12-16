using System.Text;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

namespace RagWebsite.Server.Services.Generation;

/// <summary>Ошибка обращения к LLM (сеть, таймаут, HTTP-код, пустой ответ).</summary>
public sealed class LlmException(string message, Exception? inner = null) : Exception(message, inner);

/// <summary>
/// Клиент OpenAI-совместимого Chat Completions API (POST {LLM_BASE_URL}/chat/completions).
/// Не привязан к поставщику: OpenAI, OpenRouter, шлюз организатора, Ollama, vLLM — меняется только .env.
/// </summary>
public sealed partial class LlmClient(HttpClient http, RagOptions options, ILogger<LlmClient> logger)
{
    public bool IsConfigured => options.LlmConfigured;
    public string? Model => options.LlmModel;

    public async Task<string> ChatAsync(string system, string user, CancellationToken ct)
    {
        if (!IsConfigured) throw new LlmException("LLM не настроена (LLM_BASE_URL / LLM_MODEL).");

        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct);
        timeout.CancelAfter(TimeSpan.FromSeconds(options.LlmTimeoutSec));

        var body = new ChatRequest(
            options.LlmModel!,
            [new ChatMessage("system", system), new ChatMessage("user", user)],
            options.LlmTemperature,
            options.LlmMaxTokens);

        for (var attempt = 1; ; attempt++)
        {
            try
            {
                using var request = new HttpRequestMessage(HttpMethod.Post, options.LlmBaseUrl!.TrimEnd('/') + "/chat/completions")
                {
                    // Тело с Content-Length (без chunked): так его принимают любые шлюзы
                    Content = new StringContent(JsonSerializer.Serialize(body), Encoding.UTF8, "application/json"),
                };
                if (!string.IsNullOrEmpty(options.LlmApiKey))
                    request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", options.LlmApiKey);

                using var response = await http.SendAsync(request, timeout.Token);
                if (response.StatusCode == HttpStatusCode.TooManyRequests || (int)response.StatusCode >= 500)
                {
                    if (attempt < 2)
                    {
                        logger.LogWarning("LLM вернула HTTP {Code}, повтор через 1 с", (int)response.StatusCode);
                        await Task.Delay(1000, timeout.Token);
                        continue;
                    }
                }
                if (!response.IsSuccessStatusCode)
                {
                    var error = await response.Content.ReadAsStringAsync(timeout.Token);
                    throw new LlmException($"LLM API: HTTP {(int)response.StatusCode}: {(error.Length > 300 ? error[..300] + "…" : error)}");
                }

                var payload = await response.Content.ReadFromJsonAsync<ChatResponse>(timeout.Token);
                var content = payload?.Choices?.FirstOrDefault()?.Message?.Content;
                if (string.IsNullOrWhiteSpace(content)) throw new LlmException("LLM вернула пустой ответ.");

                // Рассуждающие модели (qwen3, deepseek-r1) иногда возвращают <think>…</think> — убираем
                return ThinkBlock().Replace(content, "").Trim();
            }
            catch (OperationCanceledException ex) when (!ct.IsCancellationRequested)
            {
                throw new LlmException($"LLM не ответила за {options.LlmTimeoutSec} с.", ex);
            }
            catch (HttpRequestException ex)
            {
                throw new LlmException($"LLM недоступна: {ex.InnerException?.Message ?? ex.Message}", ex);
            }
            catch (JsonException ex)
            {
                throw new LlmException($"LLM вернула некорректный JSON: {ex.Message}", ex);
            }
        }
    }

    [GeneratedRegex(@"<think>.*?</think>", RegexOptions.Singleline)]
    private static partial Regex ThinkBlock();

    private sealed record ChatRequest(
        [property: JsonPropertyName("model")] string Model,
        [property: JsonPropertyName("messages")] List<ChatMessage> Messages,
        [property: JsonPropertyName("temperature")] double Temperature,
        [property: JsonPropertyName("max_tokens")] int MaxTokens);

    private sealed record ChatMessage(
        [property: JsonPropertyName("role")] string Role,
        [property: JsonPropertyName("content")] string Content);

    private sealed record ChatResponse([property: JsonPropertyName("choices")] List<Choice>? Choices);

    private sealed record Choice([property: JsonPropertyName("message")] ResponseMessage? Message);

    private sealed record ResponseMessage([property: JsonPropertyName("content")] string? Content);
}
