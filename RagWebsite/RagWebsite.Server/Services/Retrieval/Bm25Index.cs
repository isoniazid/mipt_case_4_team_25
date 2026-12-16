namespace RagWebsite.Server.Services.Retrieval;

/// <summary>Классический Okapi BM25 по фрагментам (baseline из ТЗ).</summary>
public sealed class Bm25Index
{
    private const double K1 = 1.5;
    private const double B = 0.75;

    private readonly Dictionary<string, List<(int Doc, int Tf)>> _postings = new();
    private readonly int[] _lengths;
    private readonly double _avgLength;
    private readonly int _count;

    public Bm25Index(IReadOnlyList<IReadOnlyList<string>> documents)
    {
        _count = documents.Count;
        _lengths = new int[_count];
        for (var i = 0; i < _count; i++)
        {
            _lengths[i] = documents[i].Count;
            foreach (var group in documents[i].GroupBy(t => t))
            {
                if (!_postings.TryGetValue(group.Key, out var list))
                    _postings[group.Key] = list = [];
                list.Add((i, group.Count()));
            }
        }
        _avgLength = _count == 0 ? 0 : Math.Max(1, _lengths.Average());
    }

    /// <summary>Возвращает (номер фрагмента, оценка) для всех фрагментов с ненулевой оценкой, по убыванию.</summary>
    public List<(int Index, double Score)> Search(IReadOnlyList<string> queryTokens)
    {
        var scores = new Dictionary<int, double>();
        foreach (var term in queryTokens.Distinct())
        {
            if (!_postings.TryGetValue(term, out var postings)) continue;
            var df = postings.Count;
            var idf = Math.Log(1 + (_count - df + 0.5) / (df + 0.5));
            foreach (var (doc, tf) in postings)
            {
                var norm = tf * (K1 + 1) / (tf + K1 * (1 - B + B * _lengths[doc] / _avgLength));
                scores[doc] = scores.GetValueOrDefault(doc) + idf * norm;
            }
        }
        return scores.OrderByDescending(kv => kv.Value).ThenBy(kv => kv.Key)
            .Select(kv => (kv.Key, kv.Value)).ToList();
    }

    /// <summary>Доля терминов запроса, которые вообще встречаются в корпусе.</summary>
    public double QueryCoverage(IReadOnlyList<string> queryTokens)
    {
        var distinct = queryTokens.Distinct().ToList();
        return distinct.Count == 0 ? 0 : (double)distinct.Count(_postings.ContainsKey) / distinct.Count;
    }
}
