namespace RagWebsite.Server;

/// <summary>
/// Минимальный загрузчик .env: ищет файл .env в корне репозитория (поднимаясь вверх от папки запуска)
/// и выставляет переменные окружения, которых ещё нет. Уже заданные переменные окружения
/// (например, из docker compose или командной строки проверяющего) имеют приоритет над .env.
/// </summary>
public static class DotEnv
{
    /// <summary>Корень репозитория (папка с Rag.slnx или .env), если его удалось найти.</summary>
    public static string? RepositoryRoot { get; private set; }

    public static string? LoadedFrom { get; private set; }

    public static void Load()
    {
        foreach (var start in new[] { Directory.GetCurrentDirectory(), AppContext.BaseDirectory })
        {
            for (var dir = new DirectoryInfo(start); dir is not null; dir = dir.Parent)
            {
                var envFile = Path.Combine(dir.FullName, ".env");
                var isRoot = File.Exists(Path.Combine(dir.FullName, "Rag.slnx"));
                if (File.Exists(envFile) || isRoot)
                {
                    RepositoryRoot ??= dir.FullName;
                    if (File.Exists(envFile))
                    {
                        Apply(envFile);
                        return;
                    }
                }
                if (isRoot) return;
            }
        }
    }

    private static void Apply(string path)
    {
        LoadedFrom = path;
        foreach (var raw in File.ReadAllLines(path))
        {
            var line = raw.Trim();
            if (line.Length == 0 || line.StartsWith('#')) continue;
            if (line.StartsWith("export ")) line = line[7..].TrimStart();

            var eq = line.IndexOf('=');
            if (eq <= 0) continue;

            var key = line[..eq].Trim();
            var value = line[(eq + 1)..].Trim();
            if (value.Length >= 2 && (value[0] == '"' && value[^1] == '"' || value[0] == '\'' && value[^1] == '\''))
                value = value[1..^1];
            else if (value.IndexOf(" #", StringComparison.Ordinal) is var hash and >= 0)
                value = value[..hash].TrimEnd(); // комментарий в конце строки

            if (Environment.GetEnvironmentVariable(key) is null)
                Environment.SetEnvironmentVariable(key, value);
        }
    }
}
