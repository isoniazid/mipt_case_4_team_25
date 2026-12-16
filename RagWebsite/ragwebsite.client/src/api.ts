// Типы и вызовы HTTP API сервиса. Поля — в snake_case, как в контракте проверки.

export type AskMode = 'local_only' | 'local_plus_external';
export type RetrieverKind = 'bm25' | 'semantic' | 'hybrid';
export type AskStatus = 'answered' | 'insufficient_evidence' | 'error';
export type ExternalStatus = 'ok' | 'disabled' | 'unavailable' | 'timeout' | 'error';

export interface Health {
    status: string;
    index_ready: boolean;
    documents_indexed: number;
    external_enabled: boolean;
    chunks_indexed: number;
    indexing_in_progress: boolean;
    data_dir: string | null;
    indexed_at: string | null;
    retriever: RetrieverKind;
    llm_configured: boolean;
    llm_model: string | null;
    embeddings_configured: boolean;
    embeddings_in_index: boolean;
    version: string;
}

export interface DocumentIssue {
    file: string;
    doc_id: string | null;
    severity: 'error' | 'warning';
    message: string;
}

export interface IndexResult {
    status: 'ok' | 'error';
    documents_indexed: number;
    chunks_indexed: number;
    elapsed_sec: number;
    data_dir: string | null;
    files_found: number;
    embeddings_built: boolean;
    issues: DocumentIssue[];
    error_message: string | null;
}

export interface AskInput {
    question: string;
    mode: AskMode;
    top_k: number;
    retriever?: RetrieverKind;
    no_cache?: boolean;
}

export interface Source {
    doc_id: string;
    source_type: 'local' | 'external';
    excerpt: string;
    url: string | null;
    title: string | null;
}

export interface Retrieved extends Source {
    rank: number;
    score: number;
}

export interface AskResult {
    status: AskStatus;
    answer: string;
    sources: Source[];
    retrieved: Retrieved[];
    external_source: { used: boolean; status: ExternalStatus; message?: string | null };
    error_message: string | null;
    retriever: string;
    generator: string;
    latency_ms: number;
    cached: boolean;
}

export interface DocumentSummary {
    doc_id: string;
    title: string;
    file: string;
    chunks: number;
    characters: number;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
    const response = await fetch(url, {
        ...init,
        headers: { 'Content-Type': 'application/json', ...init?.headers },
    });

    let body: unknown = null;
    try {
        body = await response.json();
    } catch {
        // тело не JSON
    }

    if (!response.ok) {
        const b = body as { error_message?: string; title?: string } | null;
        throw new Error(b?.error_message ?? b?.title ?? `Ошибка сервера (${response.status})`);
    }
    return body as T;
}

export const api = {
    health: () => request<Health>('/health'),
    ask: (input: AskInput) => request<AskResult>('/ask', { method: 'POST', body: JSON.stringify(input) }),
    reindex: (dataDir?: string) =>
        request<IndexResult>('/index', {
            method: 'POST',
            body: dataDir ? JSON.stringify({ data_dir: dataDir }) : '{}',
        }),
    documents: () => request<DocumentSummary[]>('/api/documents'),
    issues: () => request<DocumentIssue[]>('/api/index/issues'),
};
