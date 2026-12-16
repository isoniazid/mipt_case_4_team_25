using System.Text;
using System.Text.RegularExpressions;
using DocumentFormat.OpenXml;
using DocumentFormat.OpenXml.Packaging;
using DocumentFormat.OpenXml.Wordprocessing;

namespace RagWebsite.Server.Services.Documents;

/// <summary>Блок текста документа: абзац, заголовок или строка таблицы.</summary>
public sealed record DocBlock(string Text, bool IsHeading, bool IsTableRow);

public sealed record DocxContent(string Title, IReadOnlyList<DocBlock> Blocks);

/// <summary>
/// Читает .docx: абзацы, заголовки (по стилю/уровню структуры) и таблицы в порядке следования.
/// Строки таблиц превращаются в «Заголовок столбца: значение; …», чтобы фрагмент таблицы
/// оставался понятным и после разбиения на чанки.
/// </summary>
public static partial class DocxReader
{
    public static DocxContent Read(string path)
    {
        using var doc = WordprocessingDocument.Open(path, false);
        var body = doc.MainDocumentPart?.Document?.Body
                   ?? throw new InvalidDataException("В документе нет основной части (word/document.xml).");

        var styleNames = doc.MainDocumentPart!.StyleDefinitionsPart?.Styles?
                             .Elements<Style>()
                             .Where(s => s.StyleId?.Value is not null)
                             .ToDictionary(s => s.StyleId!.Value!, s => s.StyleName?.Val?.Value ?? "", StringComparer.OrdinalIgnoreCase)
                         ?? new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        var blocks = new List<DocBlock>();
        foreach (var element in body.ChildElements)
            ReadElement(element, styleNames, blocks);

        var title = doc.PackageProperties.Title?.Trim();
        if (string.IsNullOrWhiteSpace(title))
            title = blocks.FirstOrDefault(b => b.IsHeading)?.Text
                    ?? blocks.FirstOrDefault(b => !b.IsTableRow)?.Text
                    ?? "";
        if (title.Length > 200) title = title[..200].TrimEnd() + "…";

        return new DocxContent(title, blocks);
    }

    private static void ReadElement(OpenXmlElement element, IReadOnlyDictionary<string, string> styles, List<DocBlock> blocks)
    {
        switch (element)
        {
            case Paragraph p:
                var text = ParagraphText(p);
                if (text.Length == 0) return;
                var isList = p.ParagraphProperties?.NumberingProperties is not null;
                blocks.Add(new DocBlock(isList ? "• " + text : text, IsHeading(p, styles, text), false));
                break;

            case Table t:
                ReadTable(t, blocks);
                break;

            case SdtBlock sdt: // элементы управления содержимым (оглавление, поля форм)
                foreach (var child in sdt.SdtContentBlock?.ChildElements ?? Enumerable.Empty<OpenXmlElement>())
                    ReadElement(child, styles, blocks);
                break;
        }
    }

    private static void ReadTable(Table table, List<DocBlock> blocks)
    {
        var rows = table.Elements<TableRow>()
            .Select(r => r.Elements<TableCell>().Select(CellText).ToList())
            .Where(r => r.Any(c => c.Length > 0))
            .ToList();
        if (rows.Count == 0) return;

        // Первая строка считается шапкой, если в таблице больше одной строки и шапка заполнена
        var header = rows.Count > 1 && rows[0].All(c => c.Length > 0 && c.Length < 80) ? rows[0] : null;
        if (header is not null)
            blocks.Add(new DocBlock("Таблица: " + string.Join(" | ", header), false, true));

        foreach (var row in header is null ? rows : rows.Skip(1))
        {
            string line;
            if (header is not null && row.Count == header.Count)
                line = string.Join("; ", row.Select((c, i) => c.Length == 0 ? null : $"{header[i]}: {c}").Where(s => s is not null));
            else
                line = string.Join(" | ", row.Where(c => c.Length > 0));
            if (line.Length > 0) blocks.Add(new DocBlock(line, false, true));
        }
    }

    private static string CellText(TableCell cell) =>
        Normalize(string.Join(" ", cell.Descendants<Paragraph>().Select(ParagraphText).Where(s => s.Length > 0)));

    private static string ParagraphText(Paragraph p)
    {
        var sb = new StringBuilder();
        foreach (var node in p.Descendants())
        {
            switch (node)
            {
                case Text t: sb.Append(t.Text); break;
                case TabChar: sb.Append(' '); break;
                case Break or CarriageReturn: sb.Append(' '); break;
                case NoBreakHyphen: sb.Append('-'); break;
            }
        }
        return Normalize(sb.ToString());
    }

    private static bool IsHeading(Paragraph p, IReadOnlyDictionary<string, string> styles, string text)
    {
        if (text.Length > 200) return false;
        if (p.ParagraphProperties?.OutlineLevel?.Val?.Value is { } lvl && lvl < 9) return true;

        var styleId = p.ParagraphProperties?.ParagraphStyleId?.Val?.Value;
        if (styleId is null) return false;
        var name = (styles.TryGetValue(styleId, out var n) && n.Length > 0 ? n : styleId).ToLowerInvariant();
        return name.StartsWith("heading") || name.StartsWith("заголовок") || name is "title" or "название" or "subtitle";
    }

    private static string Normalize(string s) => Spaces().Replace(s.Replace(' ', ' '), " ").Trim();

    [GeneratedRegex(@"\s+")]
    private static partial Regex Spaces();
}
