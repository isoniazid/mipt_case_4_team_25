using RagWebsite.Server.Models;
using RagWebsite.Server.Services.Indexing;

namespace RagWebsite.Server.Services.Retrieval;

public static class RetrieverKinds
{
    public const string Bm25 = "bm25";
    public const string Semantic = "semantic";
    public const string Hybrid = "hybrid";

    public static bool IsKnown(string? value) => value is Bm25 or Semantic or Hybrid;
}

public sealed record ScoredChunk(Chunk Chunk, double Score, double Bm25Score, double? Cosine);

/// <param name="Chunks">Фрагменты по убыванию релевантности.</param>
/// <param name="TopDocuments">Лучший фрагмент каждого документа, по убыванию, — это и есть retrieved.</param>
public sealed record RetrievalResult(
    string RetrieverUsed,
    IReadOnlyList<ScoredChunk> Chunks,
    IReadOnlyList<ScoredChunk> TopDocuments,
    double MaxBm25,
    double? MaxCosine,
    double QueryCoverage);

/// <summary>
/// Поиск по индексу: BM25 (baseline), семантический (косинус эмбеддингов) и гибридный
/// (слияние двух ранжирований методом Reciprocal Rank Fusion). Если эмбеддингов нет,
/// semantic/hybrid прозрачно откатываются к BM25.
/// </summary>
public sealed class Retriever(IndexStore store, EmbeddingClient embeddings, RagOptions options, ILogger<Retriever> logger)
{
    private const int RrfK = 60;
    private const int FusionDepth = 100;

    public string DefaultKind => RetrieverKinds.IsKnown(options.Retriever) ? options.Retriever : RetrieverKinds.Hybrid;

    public async Task<RetrievalResult> SearchAsync(string question, int topDocs, string? kind, CancellationToken ct)
    {
        var index = store.Current ?? throw new InvalidOperationException("Индекс ещё не построен: вызовите POST /index.");
        var requested = RetrieverKinds.IsKnown(kind) ? kind! : DefaultKind;

        var tokens = TextAnalyzer.Tokenize(question);
        var bm25 = index.Bm25.Search(tokens);
        var bm25ByChunk = bm25.ToDictionary(x => x.Index, x => x.Score);

        List<(int Index, double Score)>? semantic = null;
        if (requested != RetrieverKinds.Bm25 && index.Snapshot.HasEmbeddings && embeddings.IsConfigured)
        {
            try
            {
                var query = await embeddings.EmbedQueryAsync(question, ct);
                semantic = index.Snapshot.Chunks
                    .Select((c, i) => (i, (double)Dot(query, c.Embedding!)))
                    .OrderByDescending(x => x.Item2).ThenBy(x => x.i)
                    .ToList();
            }
            catch (Exception ex) when (!ct.IsCancellationRequested)
            {
                logger.LogWarning("Эмбеддинг запроса не получен ({Error}) — поиск по BM25", ex.Message);
            }
        }

        string used;
        List<(int Index, double Score)> ranking;
        if (semantic is null)
        {
            used = RetrieverKinds.Bm25;
            ranking = bm25;
        }
        else if (requested == RetrieverKinds.Semantic)
        {
            used = RetrieverKinds.Semantic;
            ranking = semantic;
        }
        else
        {
            used = RetrieverKinds.Hybrid;
            var fused = new Dictionary<int, double>();
            foreach (var list in new[] { bm25, semantic })
                for (var rank = 0; rank < Math.Min(FusionDepth, list.Count); rank++)
                    fused[list[rank].Index] = fused.GetValueOrDefault(list[rank].Index) + 1.0 / (RrfK + rank + 1);
            ranking = fused.OrderByDescending(kv => kv.Value).ThenBy(kv => kv.Key).Select(kv => (kv.Key, kv.Value)).ToList();
        }

        var cosineByChunk = semantic?.ToDictionary(x => x.Index, x => x.Score);
        var chunks = ranking
            .Take(Math.Max(FusionDepth, topDocs * 4))
            .Select(x => new ScoredChunk(index.Snapshot.Chunks[x.Index], Math.Round(x.Score, 6),
                bm25ByChunk.GetValueOrDefault(x.Index), cosineByChunk?.GetValueOrDefault(x.Index)))
            .ToList();

        var topDocuments = chunks
            .GroupBy(c => c.Chunk.DocId)
            .Select(g => g.First()) // GroupBy сохраняет порядок первого появления
            .Take(topDocs)
            .ToList();

        return new RetrievalResult(used, chunks, topDocuments,
            bm25.Count > 0 ? bm25[0].Score : 0,
            semantic is { Count: > 0 } ? semantic[0].Score : null,
            index.Bm25.QueryCoverage(tokens));
    }

    private static float Dot(float[] a, float[] b)
    {
        var n = Math.Min(a.Length, b.Length);
        var sum = 0f;
        for (var i = 0; i < n; i++) sum += a[i] * b[i];
        return sum;
    }
}
