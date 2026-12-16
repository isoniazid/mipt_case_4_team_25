namespace RagWebsite.Server.Models;

// Внутренние модели индекса. Сохраняются в INDEX_DIR/index.json.

/// <summary>Документ корпуса. DocId — имя файла без .docx (правило контракта).</summary>
public sealed class DocumentRecord
{
    public required string DocId { get; init; }
    public required string Title { get; init; }
    /// <summary>Путь к файлу относительно DATA_DIR.</summary>
    public required string File { get; init; }
    public required string Sha256 { get; init; }
    public int Characters { get; init; }
}

/// <summary>Фрагмент документа — единица поиска.</summary>
public sealed class Chunk
{
    public required int Id { get; init; }
    public required string DocId { get; init; }
    /// <summary>Порядковый номер фрагмента внутри документа.</summary>
    public required int Position { get; init; }
    /// <summary>Заголовок раздела, в котором находится фрагмент (может быть пустым).</summary>
    public string Section { get; init; } = "";
    /// <summary>Текст фрагмента (то, что показывается как excerpt).</summary>
    public required string Text { get; init; }
    /// <summary>Нормированный вектор эмбеддинга (null — эмбеддинги не строились).</summary>
    public float[]? Embedding { get; set; }
}

/// <summary>Неизменяемый снимок индекса. Подменяется целиком после переиндексации.</summary>
public sealed class IndexSnapshot
{
    public const int CurrentFormat = 1;

    public int Format { get; init; } = CurrentFormat;
    public required string DataDir { get; init; }
    public required DateTimeOffset BuiltAt { get; init; }
    public string? EmbeddingsModel { get; init; }
    public required List<DocumentRecord> Documents { get; init; }
    public required List<Chunk> Chunks { get; init; }
    public List<DocumentIssue> Issues { get; init; } = [];

    public bool HasEmbeddings => EmbeddingsModel is not null && Chunks.Count > 0 && Chunks.All(c => c.Embedding is not null);
}
