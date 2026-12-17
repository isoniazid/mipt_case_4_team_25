using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.ModelBinding;
using RagWebsite.Server.Models;
using RagWebsite.Server.Services;
using RagWebsite.Server.Services.Indexing;

namespace RagWebsite.Server.Controllers;

[ApiController]
[Tags("Контракт проверки")]
public class IndexController(IndexingService indexing) : ControllerBase
{
    /// <summary>Полная переиндексация папки с .docx (синхронно).</summary>
    /// <remarks>
    /// Тело необязательно: <c>{"data_dir": "/data/host/demo"}</c> (путь внутри контейнера). Без тела — DATA_DIR
    /// retrieval-сервиса. В ответе, кроме полей контракта, есть issues — отчёт о проблемных документах.
    /// </remarks>
    [HttpPost("/index")]
    [ProducesResponseType<IndexResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType<IndexResponse>(StatusCodes.Status400BadRequest)]
    [ProducesResponseType<IndexResponse>(StatusCodes.Status503ServiceUnavailable)]
    public async Task<ActionResult<IndexResponse>> Reindex([FromBody(EmptyBodyBehavior = EmptyBodyBehavior.Allow)] IndexRequest? body, CancellationToken ct)
    {
        try
        {
            return await indexing.ReindexAsync(body?.DataDir, ct);
        }
        catch (BadRequestException ex)
        {
            return BadRequest(Error(ex.Message, body?.DataDir));
        }
        catch (ServiceUnavailableException ex)
        {
            return StatusCode(StatusCodes.Status503ServiceUnavailable, Error(ex.Message, body?.DataDir));
        }
    }

    /// <summary>Отчёт последней индексации через gateway: проблемные файлы (битые, пустые, не .docx, дубли doc_id).</summary>
    [HttpGet("/api/index/issues")]
    [Tags("Дополнительно")]
    public IEnumerable<DocumentIssue> Issues() => indexing.Last?.Issues ?? [];

    private static IndexResponse Error(string message, string? dataDir) => new("error", 0, 0, 0, dataDir, [], message);
}
