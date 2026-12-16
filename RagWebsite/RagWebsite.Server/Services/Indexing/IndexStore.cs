using System.Text.Json;
using RagWebsite.Server.Models;
using RagWebsite.Server.Services.Retrieval;

namespace RagWebsite.Server.Services.Indexing;

/// <summary>Загруженный в память индекс: снимок + структуры для поиска.</summary>
public sealed class LoadedIndex
{
    public LoadedIndex(IndexSnapshot snapshot, long version)
    {
        Snapshot = snapshot;
        Version = version;
        Documents = snapshot.Documents.ToDictionary(d => d.DocId);
        Bm25 = new Bm25Index(snapshot.Chunks
            .Select(c => (IReadOnlyList<string>)TextAnalyzer.Tokenize(IndexText(c, Documents.GetValueOrDefault(c.DocId)?.Title)))
            .ToList());
    }

    public IndexSnapshot Snapshot { get; }
    public long Version { get; }
    public Bm25Index Bm25 { get; }
    public IReadOnlyDictionary<string, DocumentRecord> Documents { get; }

    /// <summary>Текст, по которому ищем: название документа + раздел + сам фрагмент.</summary>
    public static string IndexText(Chunk c, string? title) => (title ?? "") + "\n" + c.Section + "\n" + c.Text;
}

/// <summary>
/// Хранит текущий индекс, сохраняет его в INDEX_DIR и загружает при старте.
/// Переиндексация выполняется под замком и атомарно подменяет индекс: запросы /ask во время
/// индексации продолжают работать по старому индексу.
/// </summary>
public sealed class IndexStore(RagOptions options, Indexer indexer, ILogger<IndexStore> logger)
{
    public const string IndexFileName = "index.json";
    public const string ReportFileName = "index_report.json";

    private static readonly JsonSerializerOptions FileJson = new() { WriteIndented = false };
    private static readonly JsonSerializerOptions ReportJson = new()
    {
        WriteIndented = true,
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    private readonly SemaphoreSlim _lock = new(1, 1);
    private volatile LoadedIndex? _current;
    private long _version;

    public LoadedIndex? Current => _current;
    public bool IsIndexing => _lock.CurrentCount == 0;

    /// <summary>Загружает сохранённый индекс из INDEX_DIR, если он есть. Возвращает true при успехе.</summary>
    public bool TryLoadFromDisk()
    {
        var path = Path.Combine(options.IndexDir, IndexFileName);
        if (!File.Exists(path)) return false;
        try
        {
            using var stream = File.OpenRead(path);
            var snapshot = JsonSerializer.Deserialize<IndexSnapshot>(stream, FileJson);
            if (snapshot is null || snapshot.Format != IndexSnapshot.CurrentFormat)
            {
                logger.LogWarning("Индекс {Path} старого формата — нужна переиндексация", path);
                return false;
            }

            // Если модель эмбеддингов в настройках поменялась, старые векторы несовместимы
            if (snapshot.EmbeddingsModel is not null && snapshot.EmbeddingsModel != options.EmbeddingsModel)
            {
                logger.LogWarning("Индекс построен с эмбеддингами {Old}, а в настройках {New}: семантический поиск отключён до переиндексации",
                    snapshot.EmbeddingsModel, options.EmbeddingsModel ?? "(нет)");
                foreach (var c in snapshot.Chunks) c.Embedding = null;
                snapshot = new IndexSnapshot
                {
                    DataDir = snapshot.DataDir, BuiltAt = snapshot.BuiltAt, EmbeddingsModel = null,
                    Documents = snapshot.Documents, Chunks = snapshot.Chunks, Issues = snapshot.Issues,
                };
            }

            _current = new LoadedIndex(snapshot, Interlocked.Increment(ref _version));
            logger.LogInformation("Загружен индекс: {Docs} документов, {Chunks} фрагментов, эмбеддинги: {Emb}",
                snapshot.Documents.Count, snapshot.Chunks.Count, snapshot.HasEmbeddings ? snapshot.EmbeddingsModel : "нет");
            return true;
        }
        catch (Exception ex)
        {
            logger.LogWarning(ex, "Не удалось прочитать индекс {Path} — нужна переиндексация", path);
            return false;
        }
    }

    /// <summary>Полная переиндексация папки. Параллельные вызовы выполняются по очереди.</summary>
    public async Task<IndexResponse> ReindexAsync(string? dataDir, CancellationToken ct)
    {
        var dir = string.IsNullOrWhiteSpace(dataDir)
            ? options.DataDir
            : Path.GetFullPath(dataDir, DotEnv.RepositoryRoot ?? Directory.GetCurrentDirectory());

        await _lock.WaitAsync(ct);
        try
        {
            var started = System.Diagnostics.Stopwatch.StartNew();
            var result = await indexer.BuildAsync(dir, ct);
            var snapshot = result.Snapshot;

            _current = new LoadedIndex(snapshot, Interlocked.Increment(ref _version));
            Save(snapshot, result.FilesFound);

            var elapsed = Math.Round(started.Elapsed.TotalSeconds, 2);
            logger.LogInformation("Индексация {Dir}: {Docs} документов, {Chunks} фрагментов, {Issues} замечаний за {Sec} с",
                dir, snapshot.Documents.Count, snapshot.Chunks.Count, snapshot.Issues.Count, elapsed);

            return new IndexResponse("ok", snapshot.Documents.Count, snapshot.Chunks.Count, elapsed,
                dir, result.FilesFound, snapshot.HasEmbeddings, snapshot.Issues, null);
        }
        finally
        {
            _lock.Release();
        }
    }

    private void Save(IndexSnapshot snapshot, int filesFound)
    {
        try
        {
            Directory.CreateDirectory(options.IndexDir);

            // Сначала во временный файл, потом подмена: прерванная запись не портит прежний индекс
            var path = Path.Combine(options.IndexDir, IndexFileName);
            var tmp = path + ".tmp";
            using (var stream = File.Create(tmp))
                JsonSerializer.Serialize(stream, snapshot, FileJson);
            File.Move(tmp, path, overwrite: true);

            var report = new
            {
                snapshot.DataDir,
                snapshot.BuiltAt,
                FilesFound = filesFound,
                DocumentsIndexed = snapshot.Documents.Count,
                ChunksIndexed = snapshot.Chunks.Count,
                snapshot.EmbeddingsModel,
                Issues = snapshot.Issues,
                Documents = snapshot.Documents.Select(d => new
                {
                    d.DocId, d.Title, d.File, d.Characters, d.Sha256,
                    Chunks = snapshot.Chunks.Count(c => c.DocId == d.DocId),
                }),
            };
            File.WriteAllText(Path.Combine(options.IndexDir, ReportFileName), JsonSerializer.Serialize(report, ReportJson));
        }
        catch (Exception ex)
        {
            // Индекс в памяти уже рабочий; не сохранился только файл
            logger.LogError(ex, "Не удалось сохранить индекс в {Dir}", options.IndexDir);
        }
    }
}
