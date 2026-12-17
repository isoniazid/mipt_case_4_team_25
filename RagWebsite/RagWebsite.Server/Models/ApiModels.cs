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
    string? Retriever,
    bool LlmConfigured,
    string? LlmModel,
    string Version,
    HealthComponents Components);

/// <summary>Состояние сервисов команды.</summary>
public record HealthComponents(ComponentHealth Retrieval, ComponentHealth Generation);

/// <param name="Status">ok | unavailable</param>
public record ComponentHealth(
    string Status,
    string Url,
    string? Engine = null,
    string? Version = null,
    bool? IndexReady = null,
    int? DocumentsIndexed = null,
    int? ChunksIndexed = null,
    bool? IndexingInProgress = null,
    IReadOnlyList<string>? Methods = null,
    string? DefaultMethod = null,
    bool? LlmConfigured = null,
    string? Model = null,
    string? Message = null);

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
    IReadOnlyList<DocumentIssue> Issues,
    string? ErrorMessage);

// ---------- POST /ask ----------

/// <summary>Тело POST /ask.</summary>
/// <param name="Question">Вопрос пользователя.</param>
/// <param name="Mode">"local_only" (по умолчанию) или "local_plus_external".</param>
/// <param name="TopK">Сколько кандидатов вернуть в retrieved (по умолчанию 5, не меньше 5).</param>
/// <param name="Retriever">Необязательно: метод поиска retrieval-сервиса (GET /health → components.retrieval.methods),
/// например "bm25" (baseline) или "semantic".</param>
/// <param name="NoCache">Необязательно: true — не брать ответ из кэша.</param>
/// <param name="LlmModel">Необязательно: другая LLM для этого запроса (эксперименты с комбинациями «поиск × LLM»).</param>
public record AskRequest(string? Question, string? Mode, int? TopK, string? Retriever, bool? NoCache, string? LlmModel = null);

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

// ---------- POST /search (дополнительно: только поиск, без генерации) ----------

public record SearchRequest(string? Question, int? TopK, string? Retriever);

public record SearchResponse(string Retriever, IReadOnlyList<RetrievedItem> Retrieved, long LatencyMs);
