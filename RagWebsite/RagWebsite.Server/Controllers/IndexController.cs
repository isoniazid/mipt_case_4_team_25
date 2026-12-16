using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.ModelBinding;
using RagWebsite.Server.Models;
using RagWebsite.Server.Services.Indexing;

namespace RagWebsite.Server.Controllers;

[ApiController]
[Tags("Контракт проверки")]
public class IndexController(IndexStore store, ILogger<IndexController> logger) : ControllerBase
{
    /// <summary>Полная переиндексация папки с .docx (синхронно).</summary>
    /// <remarks>
    /// Тело необязательно: <c>{"data_dir": "/path/to/documents"}</c>. Без тела берётся DATA_DIR.
    /// В ответе, кроме полей контракта, есть issues — отчёт о проблемных документах
    /// (он же сохраняется в INDEX_DIR/index_report.json).
    /// </remarks>
    [HttpPost("/index")]
    [ProducesResponseType<IndexResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType<IndexResponse>(StatusCodes.Status400BadRequest)]
    public async Task<ActionResult<IndexResponse>> Reindex([FromBody(EmptyBodyBehavior = EmptyBodyBehavior.Allow)] IndexRequest? body, CancellationToken ct)
    {
        try
        {
            return await store.ReindexAsync(body?.DataDir, ct);
        }
        catch (DirectoryNotFoundException ex)
        {
            return BadRequest(Error(ex.Message, body?.DataDir));
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            logger.LogError(ex, "Индексация не удалась");
            return StatusCode(StatusCodes.Status500InternalServerError, Error(ex.Message, body?.DataDir));
        }
    }

    private static IndexResponse Error(string message, string? dataDir) =>
        new("error", 0, 0, 0, dataDir, 0, false, [], message);
}
