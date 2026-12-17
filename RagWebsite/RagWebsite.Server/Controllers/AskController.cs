using Microsoft.AspNetCore.Mvc;
using RagWebsite.Server.Models;
using RagWebsite.Server.Services;

namespace RagWebsite.Server.Controllers;

[ApiController]
[Tags("Контракт проверки")]
public class AskController(RagService rag) : ControllerBase
{
    /// <summary>Вопрос → ответ с проверяемыми источниками.</summary>
    /// <remarks>
    /// mode: "local_only" (по умолчанию) или "local_plus_external"; top_k — сколько кандидатов вернуть в retrieved
    /// (не меньше 5). status: answered | insufficient_evidence | error. retrieved возвращается всегда.
    /// Сбой внешнего источника не ломает ответ: HTTP 200, а external_source.status = disabled/unavailable/timeout/error.
    /// Необязательные поля: retriever (метод retrieval-сервиса, например "bm25" — baseline), llm_model (другая LLM)
    /// и no_cache. Если сервис команды не ответил — status=error и error_message (HTTP 200).
    /// </remarks>
    [HttpPost("/ask")]
    [ProducesResponseType<AskResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType<AskResponse>(StatusCodes.Status400BadRequest)]
    [ProducesResponseType<AskResponse>(StatusCodes.Status503ServiceUnavailable)]
    public async Task<ActionResult<AskResponse>> Ask(AskRequest request, CancellationToken ct)
    {
        try
        {
            return await rag.AskAsync(request, ct);
        }
        catch (BadRequestException ex)
        {
            return BadRequest(Error(ex.Message));
        }
        catch (IndexNotReadyException ex)
        {
            return StatusCode(StatusCodes.Status503ServiceUnavailable, Error(ex.Message));
        }
    }

    /// <summary>Только поиск, без генерации: удобно для подсчёта HitRate@k / Recall@k и сравнения с baseline.</summary>
    [HttpPost("/search")]
    [Tags("Дополнительно")]
    [ProducesResponseType<SearchResponse>(StatusCodes.Status200OK)]
    public async Task<ActionResult<SearchResponse>> Search(SearchRequest request, CancellationToken ct)
    {
        try
        {
            return await rag.SearchAsync(request, ct);
        }
        catch (BadRequestException ex)
        {
            return BadRequest(Error(ex.Message));
        }
        catch (IndexNotReadyException ex)
        {
            return StatusCode(StatusCodes.Status503ServiceUnavailable, Error(ex.Message));
        }
        catch (ServiceUnavailableException ex)
        {
            return StatusCode(StatusCodes.Status503ServiceUnavailable, Error(ex.Message));
        }
    }

    private static AskResponse Error(string message) =>
        new(AskStatuses.Error, "", [], [], new ExternalSourceInfo(false, ExternalStatuses.Disabled), message, "", "", 0, false);
}
