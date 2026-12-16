using System.Text.RegularExpressions;

namespace RagWebsite.Server.Services.Documents;

public sealed record ChunkDraft(string Section, string Text);

/// <summary>
/// Разбивает документ на фрагменты по структуре: границы разделов (заголовки) всегда начинают новый
/// фрагмент, внутри раздела абзацы и строки таблиц набираются до ~chunkSize символов с перекрытием
/// последними блоками (~overlap символов). Слишком длинные абзацы режутся по предложениям.
/// </summary>
public sealed partial class Chunker(int chunkSize, int overlap)
{
    private readonly int _size = Math.Max(200, chunkSize);
    private readonly int _overlap = Math.Clamp(overlap, 0, Math.Max(200, chunkSize) / 2);

    public List<ChunkDraft> Split(DocxContent content)
    {
        var result = new List<ChunkDraft>();
        var buffer = new List<DocBlock>();
        var section = "";

        int Length() => buffer.Sum(b => b.Text.Length + 1);

        void Flush(bool keepOverlap)
        {
            if (buffer.Count == 0 || buffer.All(b => b.IsHeading)) return;
            result.Add(new ChunkDraft(section, string.Join("\n", buffer.Select(b => b.Text))));

            var carry = new List<DocBlock>();
            if (keepOverlap && _overlap > 0)
            {
                var total = 0;
                for (var i = buffer.Count - 1; i > 0; i--) // первый блок (часто заголовок) не переносим
                {
                    if (buffer[i].IsHeading || total + buffer[i].Text.Length > _overlap) break;
                    total += buffer[i].Text.Length;
                    carry.Insert(0, buffer[i]);
                }
            }
            buffer.Clear();
            buffer.AddRange(carry);
        }

        foreach (var block in content.Blocks)
        {
            if (block.IsHeading)
            {
                if (!buffer.All(b => b.IsHeading)) Flush(keepOverlap: false);
                else if (buffer.Count > 0 && buffer.Sum(b => b.Text.Length) > _size / 2) buffer.Clear();
                buffer.Add(block);
                section = string.Join(" / ", buffer.Where(b => b.IsHeading).Select(b => b.Text));
                continue;
            }

            if (block.Text.Length > _size)
            {
                // Длинный абзац: отдельные фрагменты по предложениям, с заголовком раздела в начале
                Flush(keepOverlap: false);
                var prefix = section.Length > 0 ? section + "\n" : "";
                foreach (var piece in SplitLong(block.Text))
                    result.Add(new ChunkDraft(section, prefix + piece));
                continue;
            }

            if (Length() + block.Text.Length > _size) Flush(keepOverlap: true);
            buffer.Add(block);
        }
        Flush(keepOverlap: false);
        return result;
    }

    private IEnumerable<string> SplitLong(string text)
    {
        var sentences = SentenceEnd().Split(text);
        var current = "";
        string? previousTail = null;
        foreach (var s in sentences)
        {
            if (current.Length > 0 && current.Length + s.Length + 1 > _size)
            {
                yield return current;
                // Перекрытие: последнее предложение предыдущего куска, если оно не слишком длинное
                current = previousTail is not null && previousTail.Length <= _overlap ? previousTail : "";
            }

            if (s.Length > _size)
            {
                // Предложение длиннее фрагмента — режем по словам
                if (current.Length > 0) { yield return current; current = ""; }
                for (var i = 0; i < s.Length; i += _size - _overlap)
                {
                    var len = Math.Min(_size, s.Length - i);
                    yield return s.Substring(i, len);
                    if (i + len >= s.Length) break;
                }
                previousTail = null;
                continue;
            }

            current = current.Length == 0 ? s : current + " " + s;
            previousTail = s;
        }
        if (current.Length > 0) yield return current;
    }

    [GeneratedRegex(@"(?<=[\.\!\?…;])\s+(?=[\p{Lu}\d«""(•-])")]
    private static partial Regex SentenceEnd();
}
