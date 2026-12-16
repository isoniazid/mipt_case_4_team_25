using System.Net;
using System.Net.Sockets;
using System.Text.Json;
using RagWebsite.Server.Models;
using RagWebsite.Server.Services.Retrieval;

namespace RagWebsite.Server.Services.External;

/// <summary>
/// Адаптер Википедии (MediaWiki API, по умолчанию ru.wikipedia.org). Один HTTP-запрос:
/// полнотекстовый поиск (generator=search) + вступления найденных статей (prop=extracts).
/// Таймаут — EXTERNAL_TIMEOUT_SEC (не более 5 с); сбои превращаются в статусы, а не исключения.
/// </summary>
public sealed class WikipediaSource(HttpClient http, RagOptions options, ILogger<WikipediaSource> logger) : IExternalSource
{
    private const int MaxExtractChars = 1500;

    public string Name => "wikipedia";

    public async Task<ExternalSearchResult> SearchAsync(string question, CancellationToken ct)
    {
        if (!options.ExternalEnabled)
            return new ExternalSearchResult(ExternalStatuses.Disabled, [], "EXTERNAL_ENABLED=false");

        var query = TextAnalyzer.KeywordQuery(question);
        if (query.Length == 0)
            return new ExternalSearchResult(ExternalStatuses.Ok, [], "в вопросе нет ключевых слов");

        var limit = Math.Clamp(options.ExternalMaxResults, 1, 5);
        var url = options.ExternalBaseUrl
                  + (options.ExternalBaseUrl.Contains('?') ? "&" : "?")
                  + "action=query&format=json&formatversion=2&redirects=1"
                  + $"&generator=search&gsrlimit={limit}&gsrsearch={Uri.EscapeDataString(query)}"
                  + $"&prop=extracts|info&inprop=url&exintro=1&explaintext=1&exlimit={limit}";

        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct);
        timeout.CancelAfter(TimeSpan.FromSeconds(options.ExternalTimeoutSec));
        try
        {
            using var response = await http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
            if ((int)response.StatusCode >= 500 || response.StatusCode == HttpStatusCode.TooManyRequests)
                return Fail(ExternalStatuses.Unavailable, $"HTTP {(int)response.StatusCode}");
            if (!response.IsSuccessStatusCode)
                return Fail(ExternalStatuses.Error, $"HTTP {(int)response.StatusCode}");

            await using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
            using var json = await JsonDocument.ParseAsync(stream, cancellationToken: timeout.Token);
            if (json.RootElement.TryGetProperty("error", out var apiError))
                return Fail(ExternalStatuses.Error, apiError.TryGetProperty("info", out var info) ? info.GetString() : "API error");

            if (!json.RootElement.TryGetProperty("query", out var q) || !q.TryGetProperty("pages", out var pages))
                return new ExternalSearchResult(ExternalStatuses.Ok, [], "ничего не найдено");

            var docs = pages.EnumerateArray()
                .Select(p => new
                {
                    Order = p.TryGetProperty("index", out var i) ? i.GetInt32() : int.MaxValue,
                    Title = p.TryGetProperty("title", out var t) ? t.GetString() ?? "" : "",
                    Url = p.TryGetProperty("fullurl", out var u) ? u.GetString() ?? "" : "",
                    Text = p.TryGetProperty("extract", out var e) ? e.GetString() ?? "" : "",
                })
                .Where(p => p.Title.Length > 0 && p.Text.Trim().Length > 0)
                .OrderBy(p => p.Order)
                .Select(p => new ExternalDocument(p.Title, p.Url, Truncate(p.Text.Trim())))
                .ToList();
            return new ExternalSearchResult(ExternalStatuses.Ok, docs);
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested)
        {
            return Fail(ExternalStatuses.Timeout, $"нет ответа за {options.ExternalTimeoutSec} с");
        }
        catch (HttpRequestException ex) when (ex.InnerException is SocketException || ex.HttpRequestError is
                                                  HttpRequestError.ConnectionError or HttpRequestError.NameResolutionError
                                                  or HttpRequestError.SecureConnectionError or HttpRequestError.ProxyTunnelError)
        {
            return Fail(ExternalStatuses.Unavailable, ex.Message);
        }
        catch (Exception ex) when (ex is HttpRequestException or JsonException or InvalidOperationException or IOException)
        {
            return Fail(ExternalStatuses.Error, ex.Message);
        }
    }

    private ExternalSearchResult Fail(string status, string? message)
    {
        logger.LogWarning("Внешний источник {Name}: {Status} ({Message}) — продолжаем по локальной базе", Name, status, message);
        return new ExternalSearchResult(status, [], message);
    }

    private static string Truncate(string text) =>
        text.Length <= MaxExtractChars ? text : text[..MaxExtractChars].TrimEnd() + "…";
}
