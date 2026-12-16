using System.Collections.Concurrent;
using System.Security.Cryptography;
using System.Text.Json;
using RagWebsite.Server.Models;
using RagWebsite.Server.Services.Documents;
using RagWebsite.Server.Services.Retrieval;

namespace RagWebsite.Server.Services.Indexing;

public sealed record IndexBuildResult(IndexSnapshot Snapshot, int FilesFound);

/// <summary>
/// Строит индекс по папке с .docx: чтение → разбиение на фрагменты → (необязательно) эмбеддинги.
/// Ничего не знает о конкретном датасете: любой корпус подключается только путём к папке.
/// Проблемы отдельных файлов не прерывают индексацию, а попадают в отчёт (issues).
/// </summary>
public sealed class Indexer(RagOptions options, EmbeddingClient embeddings, ILogger<Indexer> logger)
{
    public async Task<IndexBuildResult> BuildAsync(string dataDir, CancellationToken ct)
    {
        if (!Directory.Exists(dataDir))
            throw new DirectoryNotFoundException($"Папка с документами не найдена: {dataDir}");

        var issues = new ConcurrentBag<DocumentIssue>();
        var allFiles = Directory.EnumerateFiles(dataDir, "*", SearchOption.AllDirectories)
            .Where(f => !Path.GetFileName(f).StartsWith('.'))
            .OrderBy(f => f, StringComparer.Ordinal)
            .ToList();

        var docxFiles = new List<string>();
        foreach (var file in allFiles)
        {
            var name = Path.GetFileName(file);
            if (name.StartsWith("~$")) continue; // временные файлы Word
            if (Path.GetExtension(file).Equals(".docx", StringComparison.OrdinalIgnoreCase))
                docxFiles.Add(file);
            else if (!IsServiceFile(name))
                issues.Add(new DocumentIssue(Relative(dataDir, file), null, "warning",
                    $"Формат {Path.GetExtension(file)} не поддерживается, файл пропущен (индексируются только .docx)."));
        }

        var manifestTitles = ReadManifestTitles(dataDir, issues);
        var chunker = new Chunker(options.ChunkSize, options.ChunkOverlap);
        var parsed = new ConcurrentBag<(DocumentRecord Doc, List<ChunkDraft> Chunks)>();

        Parallel.ForEach(docxFiles, new ParallelOptions { CancellationToken = ct, MaxDegreeOfParallelism = Environment.ProcessorCount }, file =>
        {
            var relative = Relative(dataDir, file);
            var docId = Path.GetFileNameWithoutExtension(file);
            try
            {
                var content = DocxReader.Read(file);
                var drafts = chunker.Split(content);
                var characters = content.Blocks.Sum(b => b.Text.Length);
                if (drafts.Count == 0)
                    issues.Add(new DocumentIssue(relative, docId, "warning", "В документе нет текста — искать в нём нечего."));

                var title = manifestTitles.GetValueOrDefault(docId) ?? (content.Title.Length > 0 ? content.Title : docId);
                parsed.Add((new DocumentRecord
                {
                    DocId = docId,
                    Title = title,
                    File = relative,
                    Sha256 = Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(file))),
                    Characters = characters,
                }, drafts));
            }
            catch (Exception ex)
            {
                logger.LogWarning("Не удалось прочитать {File}: {Error}", relative, ex.Message);
                issues.Add(new DocumentIssue(relative, docId, "error", $"Не удалось прочитать документ: {ex.Message}"));
            }
        });

        // Стабильный порядок и проверка уникальности doc_id (одинаковые имена в разных подпапках)
        var documents = new List<DocumentRecord>();
        var chunks = new List<Chunk>();
        foreach (var group in parsed.OrderBy(p => p.Doc.File, StringComparer.Ordinal).GroupBy(p => p.Doc.DocId))
        {
            var (doc, drafts) = group.First();
            foreach (var dup in group.Skip(1))
                issues.Add(new DocumentIssue(dup.Doc.File, dup.Doc.DocId, "error",
                    $"Повторяющийся doc_id «{dup.Doc.DocId}» (уже есть {doc.File}) — файл пропущен."));

            documents.Add(doc);
            for (var i = 0; i < drafts.Count; i++)
                chunks.Add(new Chunk { Id = chunks.Count, DocId = doc.DocId, Position = i, Section = drafts[i].Section, Text = drafts[i].Text });
        }

        foreach (var id in manifestTitles.Keys.Except(documents.Select(d => d.DocId)))
            issues.Add(new DocumentIssue("manifest.jsonl", id, "warning", "Документ указан в manifest.jsonl, но файла .docx нет."));

        // Эмбеддинги — необязательная часть: при сбое остаётся рабочий лексический поиск
        string? embeddingsModel = null;
        if (embeddings.IsConfigured && chunks.Count > 0)
        {
            try
            {
                var titles = documents.ToDictionary(d => d.DocId, d => d.Title);
                var vectors = await embeddings.EmbedDocumentsAsync(
                    chunks.Select(c => LoadedIndex.IndexText(c, titles[c.DocId])).ToList(), ct);
                for (var i = 0; i < chunks.Count; i++) chunks[i].Embedding = vectors[i];
                embeddingsModel = embeddings.Model;
            }
            catch (Exception ex) when (ex is not OperationCanceledException || !ct.IsCancellationRequested)
            {
                logger.LogWarning(ex, "Эмбеддинги не построены, работает только BM25");
                foreach (var c in chunks) c.Embedding = null;
                issues.Add(new DocumentIssue("*", null, "warning",
                    $"Эмбеддинги не построены ({ex.Message}); семантический поиск недоступен, работает BM25."));
            }
        }

        var snapshot = new IndexSnapshot
        {
            DataDir = dataDir,
            BuiltAt = DateTimeOffset.UtcNow,
            EmbeddingsModel = embeddingsModel,
            Documents = documents,
            Chunks = chunks,
            Issues = issues.OrderBy(i => i.Severity == "error" ? 0 : 1).ThenBy(i => i.File, StringComparer.Ordinal).ToList(),
        };
        return new IndexBuildResult(snapshot, docxFiles.Count);
    }

    private static bool IsServiceFile(string name) =>
        name.Equals("manifest.jsonl", StringComparison.OrdinalIgnoreCase)
        || name.EndsWith(".md", StringComparison.OrdinalIgnoreCase)
        || name.EndsWith(".jsonl", StringComparison.OrdinalIgnoreCase)
        || name.EndsWith(".json", StringComparison.OrdinalIgnoreCase)
        || name.EndsWith(".csv", StringComparison.OrdinalIgnoreCase)
        || name.Equals(".gitkeep", StringComparison.OrdinalIgnoreCase);

    /// <summary>Необязательный manifest.jsonl ({"id": "...", "title": "..."}) рядом с документами или уровнем выше.</summary>
    private Dictionary<string, string?> ReadManifestTitles(string dataDir, ConcurrentBag<DocumentIssue> issues)
    {
        var result = new Dictionary<string, string?>();
        var candidates = new[] { Path.Combine(dataDir, "manifest.jsonl"), Path.Combine(Path.GetDirectoryName(dataDir.TrimEnd('/', '\\')) ?? dataDir, "manifest.jsonl") };
        var path = candidates.FirstOrDefault(File.Exists);
        if (path is null) return result;

        var lineNo = 0;
        foreach (var line in File.ReadLines(path))
        {
            lineNo++;
            if (string.IsNullOrWhiteSpace(line)) continue;
            try
            {
                using var json = JsonDocument.Parse(line);
                if (json.RootElement.TryGetProperty("id", out var id) && id.GetString() is { Length: > 0 } docId)
                {
                    var title = json.RootElement.TryGetProperty("title", out var t) ? t.GetString() : null;
                    result[docId] = string.IsNullOrWhiteSpace(title) ? null : title.Trim();
                }
            }
            catch (JsonException ex)
            {
                issues.Add(new DocumentIssue("manifest.jsonl", null, "warning", $"Строка {lineNo}: некорректный JSON ({ex.Message})."));
            }
        }
        logger.LogInformation("Прочитан {Path}: {Count} записей", path, result.Count);
        return result;
    }

    private static string Relative(string root, string file) => Path.GetRelativePath(root, file).Replace('\\', '/');
}
