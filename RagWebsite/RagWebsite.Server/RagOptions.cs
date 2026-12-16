using System.Globalization;

namespace RagWebsite.Server;

/// <summary>
/// Все настройки сервиса. Читаются из переменных окружения (или файла .env в корне репозитория)
/// с именами из контракта проверки: DATA_DIR, INDEX_DIR, EXTERNAL_*, PORT, LLM_*, MODELS_DIR.
/// Значения по умолчанию — здесь, в одном месте: после freeze их не меняем.
/// </summary>
public sealed class RagOptions
{
    // --- Контракт ---
    public required string DataDir { get; init; }
    public required string IndexDir { get; init; }
    public bool ExternalEnabled { get; init; }
    public required string ExternalBaseUrl { get; init; }
    public double ExternalTimeoutSec { get; init; }
    public int Port { get; init; }
    public string? LlmBaseUrl { get; init; }
    public string? LlmApiKey { get; init; }
    public string? LlmModel { get; init; }
    public string? ModelsDir { get; init; }

    // --- Эмбеддинги (OpenAI-совместимый /embeddings) ---
    public string? EmbeddingsBaseUrl { get; init; }
    public string? EmbeddingsApiKey { get; init; }
    public string? EmbeddingsModel { get; init; }
    public string EmbeddingsQueryPrefix { get; init; } = "";
    public string EmbeddingsDocPrefix { get; init; } = "";

    // --- Поиск и генерация ---
    public string Retriever { get; init; } = "hybrid";
    public bool AutoIndexOnStart { get; init; } = true;
    public int ChunkSize { get; init; } = 1000;
    public int ChunkOverlap { get; init; } = 200;
    /// <summary>Сколько фрагментов (чанков) отдаётся LLM как контекст.</summary>
    public int ContextChunks { get; init; } = 6;
    /// <summary>Сколько статей внешнего источника добавлять в контекст.</summary>
    public int ExternalMaxResults { get; init; } = 2;
    public double LlmTimeoutSec { get; init; } = 45;
    public double LlmTemperature { get; init; } = 0;
    public int LlmMaxTokens { get; init; } = 700;
    public bool AnswerCacheEnabled { get; init; } = true;

    public bool LlmConfigured => !string.IsNullOrWhiteSpace(LlmBaseUrl) && !string.IsNullOrWhiteSpace(LlmModel);
    public bool EmbeddingsConfigured => !string.IsNullOrWhiteSpace(EmbeddingsModel)
                                        && !string.IsNullOrWhiteSpace(EmbeddingsBaseUrl ?? LlmBaseUrl);

    public static RagOptions FromConfiguration(IConfiguration c, string contentRoot)
    {
        string? Str(string key) => string.IsNullOrWhiteSpace(c[key]) ? null : c[key]!.Trim();
        bool Bool(string key, bool def) => Str(key)?.ToLowerInvariant() switch
        {
            null => def,
            "1" or "true" or "yes" or "on" => true,
            _ => false,
        };
        int Int(string key, int def) => int.TryParse(Str(key), CultureInfo.InvariantCulture, out var v) ? v : def;
        double Dbl(string key, double def) =>
            double.TryParse(Str(key), NumberStyles.Float, CultureInfo.InvariantCulture, out var v) ? v : def;

        // Относительные пути считаем от корня репозитория (там, где лежит .env), а не от папки запуска.
        var baseDir = DotEnv.RepositoryRoot ?? contentRoot;
        string PathOf(string? value, string def) => Path.GetFullPath(value ?? def, baseDir);

        var embBase = Str("EMBEDDINGS_BASE_URL") ?? Str("LLM_BASE_URL");
        return new RagOptions
        {
            DataDir = PathOf(Str("DATA_DIR"), "data/documents"),
            IndexDir = PathOf(Str("INDEX_DIR"), "data/index"),
            ExternalEnabled = Bool("EXTERNAL_ENABLED", true),
            ExternalBaseUrl = Str("EXTERNAL_BASE_URL") ?? "https://ru.wikipedia.org/w/api.php",
            // Контракт: не более 5 секунд
            ExternalTimeoutSec = Math.Clamp(Dbl("EXTERNAL_TIMEOUT_SEC", 4), 0.5, 5),
            Port = Int("PORT", 8000),
            LlmBaseUrl = Str("LLM_BASE_URL"),
            LlmApiKey = Str("LLM_API_KEY"),
            LlmModel = Str("LLM_MODEL"),
            ModelsDir = Str("MODELS_DIR") is { } m ? PathOf(m, m) : null,
            EmbeddingsBaseUrl = embBase,
            EmbeddingsApiKey = Str("EMBEDDINGS_API_KEY") ?? Str("LLM_API_KEY"),
            EmbeddingsModel = Str("EMBEDDINGS_MODEL"),
            EmbeddingsQueryPrefix = c["EMBEDDINGS_QUERY_PREFIX"] ?? "",
            EmbeddingsDocPrefix = c["EMBEDDINGS_DOC_PREFIX"] ?? "",
            Retriever = (Str("RETRIEVER") ?? "hybrid").ToLowerInvariant(),
            AutoIndexOnStart = Bool("AUTO_INDEX_ON_START", true),
            ChunkSize = Int("CHUNK_SIZE", 1000),
            ChunkOverlap = Int("CHUNK_OVERLAP", 200),
            ContextChunks = Int("CONTEXT_CHUNKS", 6),
            ExternalMaxResults = Int("EXTERNAL_MAX_RESULTS", 2),
            LlmTimeoutSec = Dbl("LLM_TIMEOUT_SEC", 45),
            LlmTemperature = Dbl("LLM_TEMPERATURE", 0),
            LlmMaxTokens = Int("LLM_MAX_TOKENS", 700),
            AnswerCacheEnabled = Bool("ANSWER_CACHE", true),
        };
    }
}
