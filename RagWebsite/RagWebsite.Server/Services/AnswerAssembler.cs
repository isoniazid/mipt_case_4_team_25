using System.Text.RegularExpressions;
using RagWebsite.Server.Models;

namespace RagWebsite.Server.Services;

/// <summary>Фрагмент контекста: локальный чанк или статья внешнего источника. Number — его id для ссылок [n].</summary>
public sealed record ContextFragment(int Number, string DocId, string SourceType, string Title, string Section, string Text, string? Url);

/// <summary>
/// Превращает ответ generation-сервиса в ответ API: sources — уникальные процитированные документы,
/// ссылки [n] в тексте перенумеровываются так, чтобы [1] указывал на sources[0].
/// Ссылки на несуществующие фрагменты отбрасываются.
/// </summary>
public static partial class AnswerAssembler
{
    public const string RefusalText = "В доступных источниках недостаточно сведений, чтобы достоверно ответить на этот вопрос.";
    private const int MaxExcerptChars = 1200;

    public static (string Answer, List<SourceItem> Sources) Assemble(string text, IReadOnlyList<int> citations, IReadOnlyList<ContextFragment> fragments)
    {
        text = text.Trim();
        var byNumber = fragments.ToDictionary(f => f.Number);

        // Ссылки из текста; если их нет — список citations от сервиса; если и его нет — два лучших фрагмента
        var cited = Citation().Matches(text)
            .SelectMany(m => m.Groups[1].Value.Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries))
            .Select(s => int.TryParse(s, out var n) ? n : -1)
            .Where(byNumber.ContainsKey)
            .Distinct()
            .ToList();
        var renumberText = cited.Count > 0;
        if (cited.Count == 0) cited = citations.Where(byNumber.ContainsKey).Distinct().ToList();
        if (cited.Count == 0) cited = fragments.Take(2).Select(f => f.Number).ToList();

        var sources = new List<SourceItem>();
        var sourceIndexByDoc = new Dictionary<string, int>();
        var renumber = new Dictionary<int, int>();
        foreach (var number in cited)
        {
            var f = byNumber[number];
            var key = f.SourceType + ":" + f.DocId;
            if (!sourceIndexByDoc.TryGetValue(key, out var idx))
            {
                idx = sources.Count + 1;
                sourceIndexByDoc[key] = idx;
                sources.Add(new SourceItem(f.DocId, f.SourceType, Excerpt(f.Text), f.Url, f.Title));
            }
            else if (sources[idx - 1].Excerpt.Length < MaxExcerptChars && !sources[idx - 1].Excerpt.Contains(f.Text[..Math.Min(80, f.Text.Length)]))
            {
                // Несколько фрагментов одного документа — склеиваем подтверждающие отрывки
                sources[idx - 1] = sources[idx - 1] with { Excerpt = Excerpt(sources[idx - 1].Excerpt + "\n…\n" + f.Text) };
            }
            renumber[number] = idx;
        }

        var answer = !renumberText
            ? text
            : Citation().Replace(text, m =>
            {
                var numbers = m.Groups[1].Value.Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries)
                    .Select(s => int.TryParse(s, out var n) && renumber.TryGetValue(n, out var r) ? r : (int?)null)
                    .Where(n => n is not null).Distinct().ToList();
                return numbers.Count == 0 ? "" : string.Concat(numbers.Select(n => $"[{n}]"));
            });
        answer = DoubleRefs().Replace(answer, "$1"); // [1][1] → [1]

        return (answer.Trim(), sources);
    }

    public static string Excerpt(string text, int max = MaxExcerptChars) =>
        text.Length <= max ? text : text[..max].TrimEnd() + "…";

    [GeneratedRegex(@"\[(\d+(?:\s*,\s*\d+)*)\]")]
    private static partial Regex Citation();

    [GeneratedRegex(@"(\[\d+\])\1+")]
    private static partial Regex DoubleRefs();
}
