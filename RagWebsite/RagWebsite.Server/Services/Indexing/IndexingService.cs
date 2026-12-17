using RagWebsite.Server.Models;
using RagWebsite.Server.Services.Remote;

namespace RagWebsite.Server.Services.Indexing;

/// <summary>POST /index: переиндексация в retrieval-сервисе; отчёт последней индексации хранится для /api/index/issues.</summary>
public sealed class IndexingService(RetrievalServiceClient retrievalService, RagService rag)
{
    public IndexResponse? Last { get; private set; }

    public async Task<IndexResponse> ReindexAsync(string? dataDir, CancellationToken ct)
    {
        // Путь передаётся как есть: в Docker папки у gateway и retrieval смонтированы одинаково
        var dir = string.IsNullOrWhiteSpace(dataDir) ? null : dataDir.Trim();
        RemoteIndexResponse r;
        try
        {
            r = await retrievalService.IndexAsync(dir, ct);
        }
        catch (RemoteServiceException ex) when (ex.StatusCode == StatusCodes.Status400BadRequest)
        {
            throw new BadRequestException(ex.Message);
        }
        catch (RemoteServiceException ex)
        {
            throw new ServiceUnavailableException(ex.Message);
        }

        rag.ClearCache();
        var issues = (r.Issues ?? []).Select(i => new DocumentIssue(i.File, i.DocId, i.Severity, i.Message)).ToList();
        Last = new IndexResponse(r.Status, r.DocumentsIndexed, r.ChunksIndexed, Math.Round(r.ElapsedSec, 2), dir, issues, r.ErrorMessage);
        return Last;
    }
}
