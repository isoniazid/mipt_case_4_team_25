using System.Collections.Concurrent;
using System.Diagnostics;
using RagWebsite.Server.Models;
using RagWebsite.Server.Services.External;
using RagWebsite.Server.Services.Remote;

namespace RagWebsite.Server.Services;

/// <summary>Ошибка в запросе клиента (HTTP 400).</summary>
public sealed class BadRequestException(string message) : Exception(message);

/// <summary>Индекс ещё не готов (HTTP 503).</summary>
public sealed class IndexNotReadyException(string? message = null)
    : Exception(message ?? "Индекс ещё не построен: вызовите POST /index (или дождитесь окончания индексации при старте).");

/// <summary>Сервис команды не ответил при запросе, где без него ничего не сделать (HTTP 503).</summary>
public sealed class ServiceUnavailableException(string message) : Exception(message);

/// <summary>
/// Конвейер /ask: поиск в retrieval-сервисе и (в режиме local_plus_external) параллельно — во внешнем
/// источнике → контекст → generation-сервис → ответ с источниками.
/// Сбой внешнего источника меняет только external_source.status. Сбой сервиса команды — status=error
/// (HTTP 200, retrieved сохраняется, если поиск успел отработать).
/// </summary>
public sealed class RagService(
    IExternalSource external,
    RetrievalServiceClient retrievalService,
    GenerationServiceClient generationService,
    RagOptions options,
    ILogger<RagService> logger)
{
    private const int MinRetrieved = 5;
    private const int MaxTopK = 50;
    private const int CacheCapacity = 2000;

    private readonly ConcurrentDictionary<string, AskResponse> _cache = new();

    /// <summary>Найденный фрагмент.</summary>
    private sealed record Candidate(string DocId, string? Title, string Section, string Text, double Score);

    /// <param name="Chunks">Фрагменты по убыванию релевантности (из них собирается контекст).</param>
    /// <param name="TopDocuments">Лучший фрагмент каждого документа — это retrieved.</param>
    private sealed record LocalRetrieval(string Method, IReadOnlyList<Candidate> Chunks, IReadOnlyList<Candidate> TopDocuments);

    /// <summary>После переиндексации старые ответы из кэша недействительны.</summary>
    public void ClearCache() => _cache.Clear();

    public async Task<AskResponse> AskAsync(AskRequest request, CancellationToken ct)
    {
        var watch = Stopwatch.StartNew();

        var question = request.Question?.Trim() ?? "";
        if (question.Length == 0) throw new BadRequestException("Поле question обязательно.");
        if (question.Length > 4000) throw new BadRequestException("Вопрос слишком длинный (больше 4000 символов).");

        var mode = string.IsNullOrWhiteSpace(request.Mode) ? AskModes.LocalOnly : request.Mode.Trim().ToLowerInvariant();
        if (mode is not (AskModes.LocalOnly or AskModes.LocalPlusExternal))
            throw new BadRequestException($"Неизвестный mode «{request.Mode}». Допустимо: local_only, local_plus_external.");

        var method = string.IsNullOrWhiteSpace(request.Retriever) ? null : request.Retriever.Trim().ToLowerInvariant();
        var llmModel = string.IsNullOrWhiteSpace(request.LlmModel) ? null : request.LlmModel.Trim();
        var topK = Math.Clamp(request.TopK ?? 5, 1, MaxTopK);

        var cacheKey = string.Join('|', mode, method ?? "default", llmModel ?? "default", topK, options.ExternalEnabled, Normalize(question));
        if (options.AnswerCacheEnabled && request.NoCache != true && _cache.TryGetValue(cacheKey, out var cached))
            return cached with { LatencyMs = watch.ElapsedMilliseconds, Cached = true };

        // Внешний источник запрашивается параллельно с локальным поиском; у него свой таймаут
        var externalTask = mode == AskModes.LocalPlusExternal
            ? external.SearchAsync(question, ct)
            : Task.FromResult(new ExternalSearchResult(ExternalStatuses.Disabled, [], "mode=local_only"));

        LocalRetrieval retrieval;
        try
        {
            retrieval = await RetrieveAsync(question, Math.Max(topK, MinRetrieved), method, ct);
        }
        catch (ServiceUnavailableException ex)
        {
            var ext = await externalTask;
            logger.LogError("Поиск недоступен: {Error}", ex.Message);
            return new AskResponse(AskStatuses.Error, "", [], BuildRetrieved([], ext), ExternalInfo(ext, []),
                ex.Message, "unavailable", "", watch.ElapsedMilliseconds, false);
        }
        var externalResult = await externalTask;

        // Контекст: лучшие локальные фрагменты (если поиск хоть что-то нашёл) + статьи внешнего источника
        var fragments = new List<ContextFragment>();
        if (retrieval.Chunks.Count > 0 && retrieval.Chunks[0].Score > 0)
        {
            foreach (var c in retrieval.Chunks.Take(options.ContextChunks))
                fragments.Add(new ContextFragment(fragments.Count + 1, c.DocId, SourceTypes.Local, c.Title ?? c.DocId, c.Section, c.Text, null));
        }
        foreach (var doc in externalResult.Documents.Take(options.ExternalMaxResults))
            fragments.Add(new ContextFragment(fragments.Count + 1, doc.Title, SourceTypes.External, doc.Title, "", doc.Text, doc.Url));

        var retrieved = BuildRetrieved(retrieval.TopDocuments, externalResult);
        var externalInfo = ExternalInfo(externalResult, fragments);
        var g = await GenerateAsync(question, fragments, llmModel, ct);
        var response = new AskResponse(g.Status, g.Answer, g.Sources, retrieved, externalInfo, g.Error,
            retrieval.Method, g.Generator, watch.ElapsedMilliseconds, false);

        // В кэш — только «чистые» ответы, без технических сбоев
        if (options.AnswerCacheEnabled && response.Status != AskStatuses.Error
            && externalResult.Status is ExternalStatuses.Ok or ExternalStatuses.Disabled)
        {
            if (_cache.Count >= CacheCapacity) _cache.Clear();
            _cache[cacheKey] = response;
        }

        logger.LogInformation("ask mode={Mode} retriever={Retriever} generator={Generator} status={Status} external={External} sources={Sources} {Ms} мс",
            mode, retrieval.Method, response.Generator, response.Status, externalInfo.Status, response.Sources.Count, response.LatencyMs);
        return response;
    }

    public async Task<SearchResponse> SearchAsync(SearchRequest request, CancellationToken ct)
    {
        var watch = Stopwatch.StartNew();
        var question = request.Question?.Trim() ?? "";
        if (question.Length == 0) throw new BadRequestException("Поле question обязательно.");
        var method = string.IsNullOrWhiteSpace(request.Retriever) ? null : request.Retriever.Trim().ToLowerInvariant();
        var topK = Math.Clamp(request.TopK ?? 5, 1, MaxTopK);

        var retrieval = await RetrieveAsync(question, topK, method, ct);
        var empty = new ExternalSearchResult(ExternalStatuses.Disabled, []);
        return new SearchResponse(retrieval.Method, BuildRetrieved(retrieval.TopDocuments, empty), watch.ElapsedMilliseconds);
    }

    private async Task<LocalRetrieval> RetrieveAsync(string question, int topDocs, string? method, CancellationToken ct)
    {
        try
        {
            // Сервис возвращает чанки; берём с запасом, чтобы набрать topDocs разных документов
            var depth = Math.Min(Math.Max(topDocs * 4, options.ContextChunks), 200);
            var r = await retrievalService.SearchAsync(question, depth, method, ct);
            var chunks = r.Results.OrderBy(x => x.Rank)
                .Select(x => new Candidate(x.DocId, x.Title, x.Section ?? "", x.Text, x.Score)).ToList();
            var top = chunks.GroupBy(c => c.DocId).Select(g => g.First()).Take(topDocs).ToList();
            return new LocalRetrieval(r.Method, chunks, top);
        }
        catch (RemoteServiceException ex) when (ex.StatusCode == StatusCodes.Status400BadRequest)
        {
            throw new BadRequestException(ex.Message);
        }
        catch (RemoteServiceException ex) when (ex.StatusCode == StatusCodes.Status503ServiceUnavailable)
        {
            throw new IndexNotReadyException(ex.Message);
        }
        catch (RemoteServiceException ex)
        {
            throw new ServiceUnavailableException(ex.Message);
        }
    }

    private sealed record Generated(string Status, string Answer, IReadOnlyList<SourceItem> Sources, string Generator, string? Error);

    private async Task<Generated> GenerateAsync(string question, List<ContextFragment> fragments, string? llmModel, CancellationToken ct)
    {
        try
        {
            var request = fragments.Select(f => new RemoteFragment(f.Number, f.SourceType, f.DocId, f.Title,
                f.Section.Length > 0 ? f.Section : null, f.Text, f.Url)).ToList();
            var r = await generationService.GenerateAsync(question, request, llmModel, ct);
            var generator = r.Model ?? "?";
            switch (r.Status)
            {
                case AskStatuses.Answered:
                    var (answer, sources) = AnswerAssembler.Assemble(r.Answer ?? "", r.Citations ?? [], fragments);
                    return new Generated(AskStatuses.Answered, answer, sources, generator, null);
                case AskStatuses.InsufficientEvidence:
                    return new Generated(AskStatuses.InsufficientEvidence,
                        string.IsNullOrWhiteSpace(r.Answer) ? AnswerAssembler.RefusalText : r.Answer, [], generator, null);
                default:
                    logger.LogError("Generation-сервис вернул ошибку: {Error}", r.ErrorMessage);
                    return new Generated(AskStatuses.Error, "", [], generator, r.ErrorMessage ?? "generation-сервис вернул status=error");
            }
        }
        catch (RemoteServiceException ex)
        {
            logger.LogError("Generation-сервис: {Error}", ex.Message);
            return new Generated(AskStatuses.Error, "", [], "unavailable", ex.Message);
        }
    }

    private static ExternalSourceInfo ExternalInfo(ExternalSearchResult result, List<ContextFragment> fragments) => new(
        Used: result.Status == ExternalStatuses.Ok && fragments.Any(f => f.SourceType == SourceTypes.External),
        Status: result.Status,
        Message: result.Message);

    /// <summary>retrieved: лучший фрагмент каждого локального документа (doc_id уникальны), затем внешние статьи.</summary>
    private static List<RetrievedItem> BuildRetrieved(IReadOnlyList<Candidate> topDocuments, ExternalSearchResult externalResult)
    {
        var items = topDocuments
            .Select((c, i) => new RetrievedItem(c.DocId, SourceTypes.Local, i + 1, c.Score, AnswerAssembler.Excerpt(c.Text, 700), null, c.Title))
            .ToList();
        foreach (var doc in externalResult.Documents)
            items.Add(new RetrievedItem(doc.Title, SourceTypes.External, items.Count + 1, 0, AnswerAssembler.Excerpt(doc.Text, 700), doc.Url, doc.Title));
        return items;
    }

    private static string Normalize(string question) =>
        string.Join(' ', question.ToLowerInvariant().Replace('ё', 'е').Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries)).TrimEnd('?', '.', '!');
}
