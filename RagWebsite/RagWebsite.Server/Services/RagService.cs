using System.Collections.Concurrent;
using System.Diagnostics;
using RagWebsite.Server.Models;
using RagWebsite.Server.Services.External;
using RagWebsite.Server.Services.Generation;
using RagWebsite.Server.Services.Indexing;
using RagWebsite.Server.Services.Retrieval;

namespace RagWebsite.Server.Services;

/// <summary>Ошибка в запросе клиента (HTTP 400).</summary>
public sealed class BadRequestException(string message) : Exception(message);

/// <summary>Индекс ещё не готов (HTTP 503).</summary>
public sealed class IndexNotReadyException() : Exception("Индекс ещё не построен: вызовите POST /index (или дождитесь окончания индексации при старте).");

/// <summary>
/// Конвейер ответа на вопрос: поиск по локальному индексу и (в режиме local_plus_external)
/// параллельный запрос к внешнему источнику → контекст → генерация ответа с источниками.
/// Сбой внешнего источника не влияет на локальную часть: он только меняет external_source.status.
/// </summary>
public sealed class RagService(
    IndexStore store,
    Retriever retriever,
    IExternalSource external,
    AnswerGenerator generator,
    RagOptions options,
    ILogger<RagService> logger)
{
    private const int MinRetrieved = 5;
    private const int MaxTopK = 50;
    private const int CacheCapacity = 2000;

    private readonly ConcurrentDictionary<string, AskResponse> _cache = new();

    public async Task<AskResponse> AskAsync(AskRequest request, CancellationToken ct)
    {
        var watch = Stopwatch.StartNew();

        var question = request.Question?.Trim() ?? "";
        if (question.Length == 0) throw new BadRequestException("Поле question обязательно.");
        if (question.Length > 4000) throw new BadRequestException("Вопрос слишком длинный (больше 4000 символов).");

        var mode = string.IsNullOrWhiteSpace(request.Mode) ? AskModes.LocalOnly : request.Mode.Trim().ToLowerInvariant();
        if (mode is not (AskModes.LocalOnly or AskModes.LocalPlusExternal))
            throw new BadRequestException($"Неизвестный mode «{request.Mode}». Допустимо: local_only, local_plus_external.");

        if (request.Retriever is { Length: > 0 } r && !RetrieverKinds.IsKnown(r.ToLowerInvariant()))
            throw new BadRequestException($"Неизвестный retriever «{r}». Допустимо: bm25, semantic, hybrid.");

        var topK = Math.Clamp(request.TopK ?? 5, 1, MaxTopK);
        var index = store.Current ?? throw new IndexNotReadyException();

        var cacheKey = string.Join('|', index.Version, mode, request.Retriever?.ToLowerInvariant() ?? retriever.DefaultKind,
            topK, options.ExternalEnabled, Normalize(question));
        if (options.AnswerCacheEnabled && request.NoCache != true && _cache.TryGetValue(cacheKey, out var cached))
            return cached with { LatencyMs = watch.ElapsedMilliseconds, Cached = true };

        // Внешний источник запрашивается параллельно с локальным поиском; у него свой таймаут
        var externalTask = mode == AskModes.LocalPlusExternal
            ? external.SearchAsync(question, ct)
            : Task.FromResult(new ExternalSearchResult(ExternalStatuses.Disabled, [], "mode=local_only"));

        var retrieval = await retriever.SearchAsync(question, Math.Max(topK, MinRetrieved), request.Retriever?.ToLowerInvariant(), ct);
        var externalResult = await externalTask;

        // Контекст: лучшие локальные фрагменты + статьи внешнего источника
        var fragments = new List<ContextFragment>();
        var hasLocalEvidence = retrieval.MaxBm25 > 0 || retrieval.MaxCosine is > 0.2;
        if (hasLocalEvidence)
        {
            foreach (var c in retrieval.Chunks.Take(options.ContextChunks))
            {
                var title = index.Documents.GetValueOrDefault(c.Chunk.DocId)?.Title ?? c.Chunk.DocId;
                fragments.Add(new ContextFragment(fragments.Count + 1, c.Chunk.DocId, SourceTypes.Local, title, c.Chunk.Section, c.Chunk.Text, null));
            }
        }
        foreach (var doc in externalResult.Documents.Take(options.ExternalMaxResults))
            fragments.Add(new ContextFragment(fragments.Count + 1, doc.Title, SourceTypes.External, doc.Title, "", doc.Text, doc.Url));

        var retrieved = BuildRetrieved(retrieval, externalResult, topK, index);
        var externalInfo = new ExternalSourceInfo(
            Used: externalResult.Status == ExternalStatuses.Ok && fragments.Any(f => f.SourceType == SourceTypes.External),
            Status: externalResult.Status,
            Message: externalResult.Message);

        AskResponse response;
        try
        {
            var answer = await generator.GenerateAsync(question, fragments, ct);
            response = new AskResponse(answer.Status, answer.Answer, answer.Sources, retrieved, externalInfo,
                null, retrieval.RetrieverUsed, answer.Generator, watch.ElapsedMilliseconds, false);
        }
        catch (LlmException ex)
        {
            logger.LogError("Ошибка LLM: {Error}", ex.Message);
            response = new AskResponse(AskStatuses.Error, "", [], retrieved, externalInfo,
                ex.Message, retrieval.RetrieverUsed, "llm:error", watch.ElapsedMilliseconds, false);
        }

        // В кэш — только «чистые» ответы, без технических сбоев
        if (options.AnswerCacheEnabled && response.Status != AskStatuses.Error
            && externalResult.Status is ExternalStatuses.Ok or ExternalStatuses.Disabled)
        {
            if (_cache.Count >= CacheCapacity) _cache.Clear();
            _cache[cacheKey] = response;
        }

        logger.LogInformation("ask mode={Mode} retriever={Retriever} status={Status} external={External} sources={Sources} {Ms} мс",
            mode, retrieval.RetrieverUsed, response.Status, externalInfo.Status, response.Sources.Count, response.LatencyMs);
        return response;
    }

    public async Task<SearchResponse> SearchAsync(SearchRequest request, CancellationToken ct)
    {
        var watch = Stopwatch.StartNew();
        var question = request.Question?.Trim() ?? "";
        if (question.Length == 0) throw new BadRequestException("Поле question обязательно.");
        if (request.Retriever is { Length: > 0 } r && !RetrieverKinds.IsKnown(r.ToLowerInvariant()))
            throw new BadRequestException($"Неизвестный retriever «{r}». Допустимо: bm25, semantic, hybrid.");

        var index = store.Current ?? throw new IndexNotReadyException();
        var topK = Math.Clamp(request.TopK ?? 5, 1, MaxTopK);
        var retrieval = await retriever.SearchAsync(question, topK, request.Retriever?.ToLowerInvariant(), ct);
        var empty = new ExternalSearchResult(ExternalStatuses.Disabled, []);
        return new SearchResponse(retrieval.RetrieverUsed, BuildRetrieved(retrieval, empty, topK, index), watch.ElapsedMilliseconds);
    }

    /// <summary>retrieved: лучший фрагмент каждого локального документа (doc_id уникальны), затем внешние статьи.</summary>
    private static List<RetrievedItem> BuildRetrieved(RetrievalResult retrieval, ExternalSearchResult externalResult, int topK, LoadedIndex index)
    {
        var items = retrieval.TopDocuments
            .Select((c, i) => new RetrievedItem(c.Chunk.DocId, SourceTypes.Local, i + 1, c.Score,
                AnswerGenerator.Excerpt(c.Chunk.Text, 700), null, index.Documents.GetValueOrDefault(c.Chunk.DocId)?.Title))
            .ToList();
        foreach (var doc in externalResult.Documents)
            items.Add(new RetrievedItem(doc.Title, SourceTypes.External, items.Count + 1, 0, AnswerGenerator.Excerpt(doc.Text, 700), doc.Url, doc.Title));
        return items;
    }

    private static string Normalize(string question) =>
        string.Join(' ', question.ToLowerInvariant().Replace('ё', 'е').Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries)).TrimEnd('?', '.', '!');
}
