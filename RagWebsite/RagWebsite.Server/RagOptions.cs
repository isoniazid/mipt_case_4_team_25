using System.Globalization;

namespace RagWebsite.Server;

/// <summary>
/// Настройки gateway. Читаются из переменных окружения (или файла .env в корне репозитория).
/// Gateway отвечает за API по контракту, внешний источник и сборку ответа; поиск и генерация —
/// в сервисах retrieval и generation (их переменные DATA_DIR, INDEX_DIR, LLM_*, MODELS_DIR читают они сами).
/// </summary>
public sealed class RagOptions
{
    // --- Контракт ---
    public bool ExternalEnabled { get; init; }
    public required string ExternalBaseUrl { get; init; }
    public double ExternalTimeoutSec { get; init; }
    public int Port { get; init; }

    // --- Сервисы команды ---
    /// <summary>Адрес retrieval-сервиса (участник 1).</summary>
    public required string RetrievalUrl { get; init; }
    /// <summary>Адрес generation-сервиса (участник 2).</summary>
    public required string GenerationUrl { get; init; }
    public double RetrievalTimeoutSec { get; init; } = 10;
    /// <summary>Таймаут индексации: весь POST /index по контракту — не больше 5 минут.</summary>
    public double RetrievalIndexTimeoutSec { get; init; } = 290;
    /// <summary>Таймаут генерации: весь /ask по контракту — не больше 60 с.</summary>
    public double GenerationTimeoutSec { get; init; } = 50;

    // --- Сборка ответа ---
    /// <summary>Сколько локальных фрагментов отдаётся в generation как контекст.</summary>
    public int ContextChunks { get; init; } = 6;
    /// <summary>Сколько статей внешнего источника добавлять в контекст.</summary>
    public int ExternalMaxResults { get; init; } = 2;
    public bool AnswerCacheEnabled { get; init; } = true;

    public static RagOptions FromConfiguration(IConfiguration c)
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

        return new RagOptions
        {
            ExternalEnabled = Bool("EXTERNAL_ENABLED", true),
            ExternalBaseUrl = Str("EXTERNAL_BASE_URL") ?? "https://ru.wikipedia.org/w/api.php",
            // Контракт: не более 5 секунд
            ExternalTimeoutSec = Math.Clamp(Dbl("EXTERNAL_TIMEOUT_SEC", 4), 0.5, 5),
            Port = Int("PORT", 8000),
            // Локально (без Docker) сервисы слушают 8001 и 8002; в docker-compose адреса заданы явно
            RetrievalUrl = (Str("RETRIEVAL_URL") ?? "http://localhost:8001").TrimEnd('/'),
            GenerationUrl = (Str("GENERATION_URL") ?? "http://localhost:8002").TrimEnd('/'),
            RetrievalTimeoutSec = Dbl("RETRIEVAL_TIMEOUT_SEC", 10),
            RetrievalIndexTimeoutSec = Dbl("RETRIEVAL_INDEX_TIMEOUT_SEC", 290),
            GenerationTimeoutSec = Dbl("GENERATION_TIMEOUT_SEC", 50),
            ContextChunks = Int("CONTEXT_CHUNKS", 6),
            ExternalMaxResults = Int("EXTERNAL_MAX_RESULTS", 2),
            AnswerCacheEnabled = Bool("ANSWER_CACHE", true),
        };
    }
}
