namespace RagWebsite.Server.Models;

// Модели запросов и ответов HTTP API. Имена полей в JSON — snake_case, как в контракте проверки
// (политика именования включена глобально в Program.cs).

/// <summary>Режимы ответа из контракта.</summary>
public static class AskModes
{
    public const string LocalOnly = "local_only";
    public const string LocalPlusExternal = "local_plus_external";
}

/// <summary>Статусы ответа POST /ask из контракта.</summary>
public static class AskStatuses
{
    public const string Answered = "answered";
    public const string InsufficientEvidence = "insufficient_evidence";
    public const string Error = "error";
}

/// <summary>Статусы внешнего источника из контракта.</summary>
public static class ExternalStatuses
{
    public const string Ok = "ok";
    public const string Disabled = "disabled";
    public const string Unavailable = "unavailable";
    public const string Timeout = "timeout";
    public const string Error = "error";
}

public static class SourceTypes
{
    public const string Local = "local";
    public const string External = "external";
}

// ---------- GET /health ----------

public record HealthResponse(
    string Status,
    bool IndexReady,
    int DocumentsIndexed,
    bool ExternalEnabled,
    // Дополнительные поля (контракт их допускает)
    int ChunksIndexed,
    bool IndexingInProgress,
    string? DataDir,
    DateTimeOffset? IndexedAt,
    string Retriever,
    bool LlmConfigured,
    string? LlmModel,
    bool EmbeddingsConfigured,
    bool EmbeddingsInIndex,
    string Version);

// ---------- POST /index ----------

/// <summary>Тело POST /index (необязательное).</summary>
public record IndexRequest(string? DataDir);

public record DocumentIssue(string File, string? DocId, string Severity, string Message);

public record IndexResponse(
    string Status,
    int DocumentsIndexed,
    int ChunksIndexed,
    double ElapsedSec,
    // Дополнительные поля
    string? DataDir,
    int FilesFound,
    bool EmbeddingsBuilt,
    IReadOnlyList<DocumentIssue> Issues,
    string? ErrorMessage);

// ---------- POST /ask ----------

/// <summary>Тело POST /ask.</summary>
/// <param name="Question">Вопрос пользователя.</param>
/// <param name="Mode">"local_only" (по умолчанию) или "local_plus_external".</param>
/// <param name="TopK">Сколько кандидатов вернуть в retrieved (по умолчанию 5, не меньше 5).</param>
/// <param name="Retriever">Необязательно: "bm25" | "semantic" | "hybrid" — переопределить поиск (для сравнения с baseline).</param>
/// <param name="NoCache">Необязательно: true — не брать ответ из кэша.</param>
public record AskRequest(string? Question, string? Mode, int? TopK, string? Retriever, bool? NoCache);

public record SourceItem(string DocId, string SourceType, string Excerpt, string? Url, string? Title);

public record RetrievedItem(string DocId, string SourceType, int Rank, double Score, string Excerpt, string? Url, string? Title);

public record ExternalSourceInfo(bool Used, string Status, string? Message = null);

public record AskResponse(
    string Status,
    string Answer,
    IReadOnlyList<SourceItem> Sources,
    IReadOnlyList<RetrievedItem> Retrieved,
    ExternalSourceInfo ExternalSource,
    // Дополнительные поля
    string? ErrorMessage,
    string Retriever,
    string Generator,
    long LatencyMs,
    bool Cached);

// ---------- POST /search (дополнительно: только поиск, без LLM) ----------

public record SearchRequest(string? Question, int? TopK, string? Retriever);

public record SearchResponse(string Retriever, IReadOnlyList<RetrievedItem> Retrieved, long LatencyMs);

// ---------- GET /api/documents ----------

public record DocumentSummary(string DocId, string Title, string File, int Chunks, int Characters);
