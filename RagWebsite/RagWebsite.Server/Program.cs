using System.Reflection;
using System.Text.Encodings.Web;
using System.Text.Json;
using Microsoft.AspNetCore.Diagnostics;
using Microsoft.AspNetCore.Mvc;
using RagWebsite.Server;
using RagWebsite.Server.Models;
using RagWebsite.Server.Services;
using RagWebsite.Server.Services.External;
using RagWebsite.Server.Services.Indexing;
using RagWebsite.Server.Services.Remote;

// Переменные из .env в корне репозитория (уже заданные переменные окружения важнее)
DotEnv.Load();

var builder = WebApplication.CreateBuilder(args);
var options = RagOptions.FromConfiguration(builder.Configuration);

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
        "Gateway RAG-сервиса: API по контракту проверки (GET /health, POST /index, POST /ask), внешний источник (Википедия) " +
        "и сборка ответа. Поиск — retrieval-сервис, генерация — generation-сервис.";
    return Task.CompletedTask;
}));

builder.Services.AddCors(o => o.AddDefaultPolicy(p => p.AllowAnyOrigin().AllowAnyHeader().AllowAnyMethod()));

// HTTP-клиенты: таймауты задаются на каждый вызов, а пул соединений периодически обновляется (DNS)
static SocketsHttpHandler Handler() => new() { PooledConnectionLifetime = TimeSpan.FromMinutes(5) };
builder.Services.AddHttpClient<IExternalSource, WikipediaSource>(c =>
    {
        c.Timeout = Timeout.InfiniteTimeSpan;
        // Википедия требует осмысленный User-Agent у автоматических клиентов
        c.DefaultRequestHeaders.UserAgent.ParseAdd($"RagKnowledgeBase/{AppInfo.Version} (educational RAG prototype)");
    })
    .ConfigurePrimaryHttpMessageHandler(Handler).SetHandlerLifetime(Timeout.InfiniteTimeSpan);

// Сервисы команды: retrieval (участник 1) и generation (участник 2)
builder.Services.AddHttpClient<RetrievalServiceClient>(c => c.Timeout = Timeout.InfiniteTimeSpan)
    .ConfigurePrimaryHttpMessageHandler(Handler).SetHandlerLifetime(Timeout.InfiniteTimeSpan);
builder.Services.AddHttpClient<GenerationServiceClient>(c => c.Timeout = Timeout.InfiniteTimeSpan)
    .ConfigurePrimaryHttpMessageHandler(Handler).SetHandlerLifetime(Timeout.InfiniteTimeSpan);

builder.Services.AddSingleton<RagService>();
builder.Services.AddSingleton<IndexingService>();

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
app.UseStaticFiles(); // собранный React-фронтенд лежит в wwwroot (в Docker-образе)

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

app.Run();

static void LogConfiguration(ILogger logger, RagOptions o)
{
    logger.LogInformation("RAG gateway {Version}, порт {Port}. Swagger: http://localhost:{Port}/docs", AppInfo.Version, o.Port, o.Port);
    logger.LogInformation(".env: {Env}", DotEnv.LoadedFrom ?? "не найден (используются переменные окружения)");
    logger.LogInformation("Retrieval-сервис: {Retrieval}; generation-сервис: {Generation}", o.RetrievalUrl, o.GenerationUrl);
    logger.LogInformation("Внешний источник: {State} {Url}, таймаут {Timeout} с",
        o.ExternalEnabled ? "включён" : "выключен", o.ExternalBaseUrl, o.ExternalTimeoutSec);
}

/// <summary>Версия релиза (из файла VERSION в корне решения).</summary>
public static class AppInfo
{
    public static readonly string Version = typeof(AppInfo).Assembly
        .GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion.Split('+')[0] ?? "dev";
}
