using Microsoft.AspNetCore.Mvc;
using RagWebsite.Server.Models;
using RagWebsite.Server.Services.Indexing;

namespace RagWebsite.Server.Controllers;

[ApiController]
[Route("api")]
[Tags("Дополнительно")]
public class DocumentsController(IndexStore store) : ControllerBase
{
    /// <summary>Список проиндексированных документов.</summary>
    [HttpGet("documents")]
    public IEnumerable<DocumentSummary> GetDocuments()
    {
        var index = store.Current;
        if (index is null) return [];
        var chunks = index.Snapshot.Chunks.GroupBy(c => c.DocId).ToDictionary(g => g.Key, g => g.Count());
        return index.Snapshot.Documents.Select(d =>
            new DocumentSummary(d.DocId, d.Title, d.File, chunks.GetValueOrDefault(d.DocId), d.Characters));
    }

    /// <summary>Отчёт последней индексации: проблемные файлы (ошибки чтения, пустые, дубли doc_id, неподдерживаемые форматы).</summary>
    [HttpGet("index/issues")]
    public IEnumerable<DocumentIssue> GetIssues() => store.Current?.Snapshot.Issues ?? [];

    /// <summary>Все фрагменты документа — чтобы проверить, как он разбит на чанки.</summary>
    [HttpGet("documents/{docId}/chunks")]
    public ActionResult<IEnumerable<object>> GetChunks(string docId)
    {
        var index = store.Current;
        if (index is null || !index.Documents.ContainsKey(docId)) return NotFound();
        return Ok(index.Snapshot.Chunks.Where(c => c.DocId == docId)
            .Select(c => new { c.Position, c.Section, c.Text, Characters = c.Text.Length }));
    }
}
