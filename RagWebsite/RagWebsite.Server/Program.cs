using System.Reflection;
using System.Text.Encodings.Web;
using System.Text.Json;
using Microsoft.AspNetCore.Diagnostics;
using Microsoft.AspNetCore.Mvc;
using RagWebsite.Server;
using RagWebsite.Server.Models;
using RagWebsite.Server.Services;
using RagWebsite.Server.Services.External;
using RagWebsite.Server.Services.Generation;
using RagWebsite.Server.Services.Indexing;
using RagWebsite.Server.Services.Retrieval;

// Переменные из .env в корне репозитория (уже заданные переменные окружения важнее)
DotEnv.Load();

var builder = WebApplication.CreateBuilder(args);
var options = RagOptions.FromConfiguration(builder.Configuration, builder.Environment.ContentRootPath);

// Порт — из переменной PORT (контракт), слушаем все интерфейсы: и в Docker, и локально
builder.WebHost.UseUrls($"http://0.0.0.0:{options.Port}");

builder.Services.AddSingleton(options);

// JSON в стиле контракта: snake_case, кириллица без \uXXXX
void ConfigureJson(JsonSerializerOptions json)
{
    json.PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower;
    json.Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping;
}
builder.Services.AddControllers()
    .AddJsonOptions(o => ConfigureJson(o.JsonSerializerOptions))
    .ConfigureApiBehaviorOptions(o => o.InvalidModelStateResponseFactory = context =>
    {
        // Некорректный JSON или типы полей — ответ в формате контракта, а не ProblemDetails
        var errors = context.ModelState
            .Where(e => e.Value?.Errors.Count > 0)
            .Select(e => $"{e.Key}: {string.Join(" ", e.Value!.Errors.Select(x => x.ErrorMessage))}");
        return new BadRequestObjectResult(new { status = AskStatuses.Error, error_message = "Некорректный запрос. " + string.Join("; ", errors) });
    });
builder.Services.ConfigureHttpJsonOptions(o => ConfigureJson(o.SerializerOptions));

builder.Services.AddOpenApi(o => o.AddDocumentTransformer((doc, _, _) =>
{
    doc.Info.Title = "RAG по базе знаний — API";
    doc.Info.Version = AppInfo.Version;
    doc.Info.Description =
        "Сервис поиска и ответов по .docx-документам с проверяемыми источниками и внешним источником (Википедия). " +
        "Обязательные эндпоинты контракта проверки: GET /health, POST /index, POST /ask.";
    return Task.CompletedTask;
}));

builder.Services.AddCors(o => o.AddDefaultPolicy(p => p.AllowAnyOrigin().AllowAnyHeader().AllowAnyMethod()));

// HTTP-клиенты: таймауты задаются на каждый вызов, а пул соединений периодически обновляется (DNS)
static SocketsHttpHandler Handler() => new() { PooledConnectionLifetime = TimeSpan.FromMinutes(5) };
builder.Services.AddHttpClient<EmbeddingClient>(c => c.Timeout = Timeout.InfiniteTimeSpan)
    .ConfigurePrimaryHttpMessageHandler(Handler).SetHandlerLifetime(Timeout.InfiniteTimeSpan);
builder.Services.AddHttpClient<LlmClient>(c => c.Timeout = Timeout.InfiniteTimeSpan)
    .ConfigurePrimaryHttpMessageHandler(Handler).SetHandlerLifetime(Timeout.InfiniteTimeSpan);
builder.Services.AddHttpClient<IExternalSource, WikipediaSource>(c =>
    {
        c.Timeout = Timeout.InfiniteTimeSpan;
        // Википедия требует осмысленный User-Agent у автоматических клиентов
        c.DefaultRequestHeaders.UserAgent.ParseAdd($"RagKnowledgeBase/{AppInfo.Version} (educational RAG prototype)");
    })
    .ConfigurePrimaryHttpMessageHandler(Handler).SetHandlerLifetime(Timeout.InfiniteTimeSpan);

builder.Services.AddSingleton<Indexer>();
builder.Services.AddSingleton<IndexStore>();
builder.Services.AddSingleton<Retriever>();
builder.Services.AddSingleton<AnswerGenerator>();
builder.Services.AddSingleton<RagService>();

var app = builder.Build();

LogConfiguration(app.Logger, options);

// Любая необработанная ошибка — JSON в формате контракта, а не HTML-страница
app.UseExceptionHandler(errorApp => errorApp.Run(async context =>
{
    var error = context.Features.Get<IExceptionHandlerFeature>()?.Error;
    context.Response.StatusCode = StatusCodes.Status500InternalServerError;
    await context.Response.WriteAsJsonAsync(new { status = AskStatuses.Error, error_message = error?.Message ?? "Внутренняя ошибка" });
}));

app.UseCors();
app.UseDefaultFiles();
app.UseStaticFiles(); // собранная React-морда лежит в wwwroot (в Docker-образе)

app.MapOpenApi(); // /openapi/v1.json
app.UseSwaggerUI(o =>
{
    o.SwaggerEndpoint("/openapi/v1.json", "RAG API");
    o.RoutePrefix = "docs"; // Swagger UI: /docs
    o.DocumentTitle = "RAG API — Swagger";
});

app.MapControllers();
app.MapGet("/api/version", () => new { version = AppInfo.Version }).ExcludeFromDescription();
app.MapFallbackToFile("index.html");

// Индекс: загружаем сохранённый, а если его нет — строим в фоне (сервис отвечает на /health сразу)
var store = app.Services.GetRequiredService<IndexStore>();
if (!store.TryLoadFromDisk() && options.AutoIndexOnStart)
{
    if (Directory.Exists(options.DataDir) && Directory.EnumerateFiles(options.DataDir, "*.docx", SearchOption.AllDirectories).Any())
    {
        _ = Task.Run(async () =>
        {
            try { await store.ReindexAsync(null, app.Lifetime.ApplicationStopping); }
            catch (Exception ex) when (ex is not OperationCanceledException) { app.Logger.LogError(ex, "Автоиндексация при старте не удалась"); }
        });
    }
    else
    {
        app.Logger.LogWarning("Индекса нет, а в {Dir} нет .docx — положите документы и вызовите POST /index", options.DataDir);
    }
}

app.Run();

static void LogConfiguration(ILogger logger, RagOptions o)
{
    logger.LogInformation("RAG-сервис {Version}, порт {Port}. Swagger: http://localhost:{Port}/docs", AppInfo.Version, o.Port, o.Port);
    logger.LogInformation(".env: {Env}", DotEnv.LoadedFrom ?? "не найден (используются переменные окружения)");
    logger.LogInformation("DATA_DIR={DataDir}  INDEX_DIR={IndexDir}", o.DataDir, o.IndexDir);
    logger.LogInformation("LLM: {Llm}", o.LlmConfigured ? $"{o.LlmModel} @ {o.LlmBaseUrl}" : "не настроена (режим без LLM: ответ = найденный фрагмент)");
    logger.LogInformation("Эмбеддинги: {Emb}; поиск по умолчанию: {Retriever}",
        o.EmbeddingsConfigured ? $"{o.EmbeddingsModel} @ {o.EmbeddingsBaseUrl}" : "не настроены (только BM25)", o.Retriever);
    logger.LogInformation("Внешний источник: {State} {Url}, таймаут {Timeout} с",
        o.ExternalEnabled ? "включён" : "выключен", o.ExternalBaseUrl, o.ExternalTimeoutSec);
}

/// <summary>Версия релиза (из файла VERSION в корне решения).</summary>
public static class AppInfo
{
    public static readonly string Version = typeof(AppInfo).Assembly
        .GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion.Split('+')[0] ?? "dev";
}
