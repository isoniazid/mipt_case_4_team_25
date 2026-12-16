using Microsoft.AspNetCore.Mvc;
using RagWebsite.Server.Models;
using RagWebsite.Server.Services.Indexing;
using RagWebsite.Server.Services.Retrieval;

namespace RagWebsite.Server.Controllers;

[ApiController]
[Tags("Контракт проверки")]
public class HealthController(IndexStore store, Retriever retriever, RagOptions options) : ControllerBase
{
    /// <summary>Готовность сервиса: построен ли индекс, сколько документов, включён ли внешний источник.</summary>
    /// <remarks>Всегда 200, пока процесс жив. Индекс может быть ещё не готов (index_ready=false) — тогда вызовите POST /index.</remarks>
    [HttpGet("/health")]
    public HealthResponse Get()
    {
        var index = store.Current;
        return new HealthResponse(
            Status: "ok",
            IndexReady: index is not null,
            DocumentsIndexed: index?.Snapshot.Documents.Count ?? 0,
            ExternalEnabled: options.ExternalEnabled,
            ChunksIndexed: index?.Snapshot.Chunks.Count ?? 0,
            IndexingInProgress: store.IsIndexing,
            DataDir: index?.Snapshot.DataDir ?? options.DataDir,
            IndexedAt: index?.Snapshot.BuiltAt,
            Retriever: retriever.DefaultKind,
            LlmConfigured: options.LlmConfigured,
            LlmModel: options.LlmConfigured ? options.LlmModel : null,
            EmbeddingsConfigured: options.EmbeddingsConfigured,
            EmbeddingsInIndex: index?.Snapshot.HasEmbeddings ?? false,
            Version: AppInfo.Version);
    }
}
