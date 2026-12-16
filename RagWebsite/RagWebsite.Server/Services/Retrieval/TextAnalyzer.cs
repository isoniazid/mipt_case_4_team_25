using System.Text;
using Lucene.Net.Tartarus.Snowball.Ext;

namespace RagWebsite.Server.Services.Retrieval;

/// <summary>
/// Токенизация для лексического поиска: нижний регистр, ё→е, разбиение по не-буквам/цифрам,
/// стоп-слова и стемминг Snowball (русский для кириллицы, английский для латиницы).
/// </summary>
public static class TextAnalyzer
{
    private static readonly HashSet<string> StopWords =
    [
        // русские
        "и", "в", "во", "не", "что", "он", "на", "я", "с", "со", "как", "а", "то", "все", "она", "так", "его", "но",
        "да", "ты", "к", "у", "же", "вы", "за", "бы", "по", "только", "ее", "мне", "было", "вот", "от", "меня", "еще",
        "нет", "о", "из", "ему", "теперь", "когда", "даже", "ну", "вдруг", "ли", "если", "уже", "или", "ни", "быть",
        "был", "него", "до", "вас", "нибудь", "опять", "уж", "вам", "ведь", "там", "потом", "себя", "ничего", "ей",
        "может", "они", "тут", "где", "есть", "надо", "ней", "для", "мы", "тебя", "их", "чем", "была", "сам", "чтоб",
        "без", "будто", "чего", "раз", "тоже", "себе", "под", "будет", "ж", "тогда", "кто", "этот", "того", "потому",
        "этого", "какой", "совсем", "ним", "здесь", "этом", "один", "почти", "мой", "тем", "чтобы", "нее", "сейчас",
        "были", "куда", "зачем", "всех", "никогда", "можно", "при", "наконец", "два", "об", "другой", "хоть", "после",
        "над", "больше", "тот", "через", "эти", "нас", "про", "всего", "них", "какая", "много", "разве", "три", "эту",
        "моя", "впрочем", "хорошо", "свою", "этой", "перед", "иногда", "лучше", "чуть", "том", "нельзя", "такой", "им",
        "более", "всегда", "конечно", "всю", "между", "это", "какие", "каких", "какое", "каков", "какова", "ли",
        // английские
        "the", "a", "an", "of", "to", "in", "and", "or", "is", "are", "was", "were", "be", "for", "on", "with", "as",
        "by", "at", "it", "this", "that", "from", "what", "which", "who", "how",
    ];

    [ThreadStatic] private static RussianStemmer? _ru;
    [ThreadStatic] private static EnglishStemmer? _en;

    public static List<string> Tokenize(string text)
    {
        var tokens = new List<string>();
        var sb = new StringBuilder();
        foreach (var ch in text)
        {
            if (char.IsLetterOrDigit(ch))
            {
                var c = char.ToLowerInvariant(ch);
                sb.Append(c == 'ё' ? 'е' : c);
            }
            else if (sb.Length > 0)
            {
                Emit(sb.ToString(), tokens);
                sb.Clear();
            }
        }
        if (sb.Length > 0) Emit(sb.ToString(), tokens);
        return tokens;
    }

    private static readonly HashSet<string> QuestionWords =
    [
        "сколько", "почему", "каким", "какому", "какую", "каком", "образом", "является", "являются", "означает",
        "расскажи", "расскажите", "скажи", "подскажите", "объясни", "нужно", "необходимо", "указано", "указаны",
        "документах", "документе", "документам",
    ];

    /// <summary>
    /// Ключевые слова вопроса без стоп-слов и стемминга — запрос для внешнего полнотекстового поиска.
    /// </summary>
    public static string KeywordQuery(string question, int maxWords = 8)
    {
        var words = new List<string>();
        var sb = new StringBuilder();
        foreach (var ch in question + " ")
        {
            if (char.IsLetterOrDigit(ch) || ch == '-') { sb.Append(ch); continue; }
            if (sb.Length == 0) continue;
            var word = sb.ToString().Trim('-');
            sb.Clear();
            var lower = word.ToLowerInvariant();
            if (word.Length < 2 || StopWords.Contains(lower) || QuestionWords.Contains(lower)) continue;
            if (!words.Contains(word, StringComparer.OrdinalIgnoreCase)) words.Add(word);
        }
        return string.Join(' ', words.Take(maxWords));
    }

    private static void Emit(string word, List<string> tokens)
    {
        if (StopWords.Contains(word)) return;
        var isDigits = word.All(char.IsDigit);
        if (!isDigits && word.Length < 2) return;
        tokens.Add(isDigits ? word : Stem(word));
    }

    private static string Stem(string word)
    {
        if (word.Any(c => c is >= 'а' and <= 'я'))
        {
            _ru ??= new RussianStemmer();
            _ru.SetCurrent(word);
            _ru.Stem();
            return _ru.Current;
        }
        if (word.All(c => c is >= 'a' and <= 'z'))
        {
            _en ??= new EnglishStemmer();
            _en.SetCurrent(word);
            _en.Stem();
            return _en.Current;
        }
        return word; // смешанные коды, номера документов и т.п. — как есть
    }
}
