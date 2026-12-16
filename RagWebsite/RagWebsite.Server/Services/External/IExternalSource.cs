namespace RagWebsite.Server.Services.External;

/// <summary>Статья/страница внешнего источника, пригодная как фрагмент контекста.</summary>
public sealed record ExternalDocument(string Title, string Url, string Text);

/// <param name="Status">Один из ExternalStatuses: ok | disabled | unavailable | timeout | error.</param>
public sealed record ExternalSearchResult(string Status, IReadOnlyList<ExternalDocument> Documents, string? Message = null);

/// <summary>
/// Контракт адаптера внешнего источника знаний. Новый источник (РуВики, внутренний портал и т.п.)
/// добавляется ещё одной реализацией этого интерфейса и регистрацией в Program.cs.
/// Реализация НЕ должна бросать исключения: любой сбой превращается в статус, чтобы локальный
/// поиск продолжал работать. Во внешний источник уходит только текст вопроса — локальные документы
/// туда не передаются.
/// </summary>
public interface IExternalSource
{
    string Name { get; }

    Task<ExternalSearchResult> SearchAsync(string question, CancellationToken ct);
}
