using Microsoft.AspNetCore.Mvc;
using RagWebsite.Server.Models;
using RagWebsite.Server.Services.Remote;

namespace RagWebsite.Server.Controllers;

[ApiController]
[Tags("Контракт проверки")]
public class HealthController(RetrievalServiceClient retrievalService, GenerationServiceClient generationService, RagOptions options)
    : ControllerBase
{
    /// <summary>Готовность сервиса: построен ли индекс, сколько документов, включён ли внешний источник.</summary>
    /// <remarks>
    /// Всегда 200, пока gateway жив. index_ready и documents_indexed — из retrieval-сервиса; если он недоступен,
    /// index_ready=false. components — состояние retrieval- и generation-сервисов (ok / unavailable).
    /// </remarks>
    [HttpGet("/health")]
    public async Task<HealthResponse> Get(CancellationToken ct)
    {
        var retrievalTask = retrievalService.CheckAsync(ct);
        var generationTask = generationService.CheckAsync(ct);
        var retrieval = await retrievalTask;
        var generation = await generationTask;

        return new HealthResponse(
            Status: "ok",
            IndexReady: retrieval.IndexReady == true,
            DocumentsIndexed: retrieval.DocumentsIndexed ?? 0,
            ExternalEnabled: options.ExternalEnabled,
            ChunksIndexed: retrieval.ChunksIndexed ?? 0,
            IndexingInProgress: retrieval.IndexingInProgress == true,
            Retriever: retrieval.DefaultMethod,
            LlmConfigured: generation.LlmConfigured == true,
            LlmModel: generation.Model,
            Version: AppInfo.Version,
            Components: new HealthComponents(retrieval, generation));
    }
}
