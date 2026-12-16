using System.Text;
using System.Text.RegularExpressions;
using RagWebsite.Server.Models;

namespace RagWebsite.Server.Services.Generation;

/// <summary>Фрагмент контекста для LLM: локальный чанк или статья внешнего источника.</summary>
public sealed record ContextFragment(int Number, string DocId, string SourceType, string Title, string Section, string Text, string? Url);

public sealed record GeneratedAnswer(string Status, string Answer, IReadOnlyList<SourceItem> Sources, string Generator);

/// <summary>
/// Формирует ответ по найденным фрагментам. С LLM: промпт из Prompts/*.txt, ответ со ссылками [n],
/// источники — только реально процитированные фрагменты; маркер НЕДОСТАТОЧНО_ДАННЫХ → отказ.
/// Без LLM (LLM_BASE_URL пуст) — «экстрактивный» режим: показывает самый релевантный фрагмент.
/// </summary>
public sealed partial class AnswerGenerator
{
    public const string RefusalMarker = "НЕДОСТАТОЧНО_ДАННЫХ";
    public const string RefusalText = "В доступных источниках недостаточно сведений, чтобы достоверно ответить на этот вопрос.";
    private const int MaxExcerptChars = 1200;

    private readonly LlmClient _llm;
    private readonly string _systemPrompt;
    private readonly string _userTemplate;

    public AnswerGenerator(LlmClient llm)
    {
        _llm = llm;
        var dir = Path.Combine(AppContext.BaseDirectory, "Prompts");
        _systemPrompt = File.ReadAllText(Path.Combine(dir, "system.txt")).Trim();
        _userTemplate = File.ReadAllText(Path.Combine(dir, "user.txt")).Trim();
    }

    public bool UsesLlm => _llm.IsConfigured;

    public async Task<GeneratedAnswer> GenerateAsync(string question, IReadOnlyList<ContextFragment> fragments, CancellationToken ct)
    {
        if (fragments.Count == 0)
            return new GeneratedAnswer(AskStatuses.InsufficientEvidence, RefusalText, [], "none");

        if (!_llm.IsConfigured)
            return Extractive(fragments);

        var user = _userTemplate
            .Replace("{context}", BuildContext(fragments))
            .Replace("{question}", Sanitize(question));
        var raw = await _llm.ChatAsync(_systemPrompt, user, ct); // LlmException обрабатывается выше
        return Parse(raw, fragments, $"llm:{_llm.Model}");
    }

    private static string BuildContext(IReadOnlyList<ContextFragment> fragments)
    {
        var sb = new StringBuilder();
        foreach (var f in fragments)
        {
            sb.Append($"<fragment id=\"{f.Number}\" source=\"{f.SourceType}\" doc_id=\"{Attr(f.DocId)}\" title=\"{Attr(f.Title)}\"");
            if (f.Section.Length > 0) sb.Append($" section=\"{Attr(f.Section)}\"");
            sb.Append(">\n").Append(Sanitize(f.Text)).Append("\n</fragment>\n");
        }
        return sb.ToString().TrimEnd();
    }

    /// <summary>Не даём тексту документа «закрыть» тег фрагмента и выдать себя за инструкцию.</summary>
    private static string Sanitize(string text) =>
        FragmentTag().Replace(text, m => m.Value.Replace("<", "‹").Replace(">", "›"));

    private static string Attr(string s) => s.Replace("\"", "'").Replace("\n", " ");

    private static GeneratedAnswer Parse(string raw, IReadOnlyList<ContextFragment> fragments, string generator)
    {
        var text = raw.Trim();
        var withoutMarker = text.Replace(RefusalMarker, "").Trim(' ', '.', '\n', '—', '-', ':');
        if (text.Contains(RefusalMarker) && (text.StartsWith(RefusalMarker) || withoutMarker.Length < 20))
            return new GeneratedAnswer(AskStatuses.InsufficientEvidence, RefusalText, [], generator);

        var byNumber = fragments.ToDictionary(f => f.Number);
        var cited = Citation().Matches(text)
            .SelectMany(m => m.Groups[1].Value.Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries))
            .Select(s => int.TryParse(s, out var n) ? n : -1)
            .Where(byNumber.ContainsKey)
            .Distinct()
            .ToList();

        // Модель ответила, но не сослалась ни на один фрагмент — показываем самые релевантные как источники
        var fallback = cited.Count == 0;
        if (fallback) cited = fragments.Take(2).Select(f => f.Number).ToList();

        // Источники — уникальные документы в порядке первого цитирования; ссылки [n] в тексте
        // перенумеровываются так, чтобы [1] указывал на sources[0]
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

        var answer = fallback
            ? text
            : Citation().Replace(text, m =>
            {
                var numbers = m.Groups[1].Value.Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries)
                    .Select(s => int.TryParse(s, out var n) && renumber.TryGetValue(n, out var r) ? r : (int?)null)
                    .Where(n => n is not null).Distinct().ToList();
                return numbers.Count == 0 ? "" : string.Concat(numbers.Select(n => $"[{n}]"));
            });
        answer = DoubleRefs().Replace(answer, "$1"); // [1][1] → [1]

        return new GeneratedAnswer(AskStatuses.Answered, answer.Trim(), sources, generator);
    }

    private static GeneratedAnswer Extractive(IReadOnlyList<ContextFragment> fragments)
    {
        var best = fragments[0];
        var sources = new List<SourceItem> { new(best.DocId, best.SourceType, Excerpt(best.Text), best.Url, best.Title) };
        var answer = $"[Режим без LLM: показан наиболее релевантный фрагмент] {Excerpt(best.Text, 600)} [1]";
        return new GeneratedAnswer(AskStatuses.Answered, answer, sources, "extractive");
    }

    public static string Excerpt(string text, int max = MaxExcerptChars) =>
        text.Length <= max ? text : text[..max].TrimEnd() + "…";

    [GeneratedRegex(@"\[(\d+(?:\s*,\s*\d+)*)\]")]
    private static partial Regex Citation();

    [GeneratedRegex(@"(\[\d+\])\1+")]
    private static partial Regex DoubleRefs();

    [GeneratedRegex(@"</?\s*fragments?\b[^>]*>", RegexOptions.IgnoreCase)]
    private static partial Regex FragmentTag();
}
