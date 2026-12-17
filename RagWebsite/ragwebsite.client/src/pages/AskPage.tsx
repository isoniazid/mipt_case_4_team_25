import {
    Alert,
    Badge,
    Box,
    Button,
    Card,
    Checkbox,
    Field,
    Flex,
    Heading,
    HStack,
    Input,
    Link,
    NativeSelect,
    Stack,
    Table,
    Text,
    Textarea,
} from '@chakra-ui/react';
import { Fragment, useState } from 'react';
import type { ReactNode } from 'react';
import { LuExternalLink, LuSearch } from 'react-icons/lu';
import { api } from '../api';
import type { AskMode, AskResult, ExternalStatus, Health, RetrieverKind, Source } from '../api';
import { showError } from '../components/ui/toaster-store';

const STATUS_VIEW: Record<AskResult['status'], { label: string; color: string }> = {
    answered: { label: 'Ответ найден', color: 'green' },
    insufficient_evidence: { label: 'Недостаточно данных', color: 'orange' },
    error: { label: 'Ошибка', color: 'red' },
};

const EXTERNAL_VIEW: Record<ExternalStatus, { label: string; color: string }> = {
    ok: { label: 'Википедия: ok', color: 'green' },
    disabled: { label: 'Википедия: не используется', color: 'gray' },
    unavailable: { label: 'Википедия: недоступна', color: 'orange' },
    timeout: { label: 'Википедия: таймаут', color: 'orange' },
    error: { label: 'Википедия: ошибка', color: 'red' },
};

/** Текст ответа, где ссылки [n] превращены в значки с подсказкой-источником. */
function AnswerText({ text, sources }: { text: string; sources: Source[] }) {
    const parts = text.split(/(\[\d+\])/g);
    return (
        <Text whiteSpace="pre-wrap" lineHeight="tall">
            {parts.map((part, i) => {
                const m = /^\[(\d+)\]$/.exec(part);
                if (!m) return <Fragment key={i}>{part}</Fragment>;
                const source = sources[Number(m[1]) - 1];
                return (
                    <Badge
                        key={i}
                        size="xs"
                        cursor="pointer"
                        colorPalette={source?.source_type === 'external' ? 'purple' : 'blue'}
                        verticalAlign="super"
                        mx="0.5"
                        title={source ? `${source.doc_id}${source.title ? ' — ' + source.title : ''}` : ''}
                        onClick={(e: React.MouseEvent) => {
                            e.preventDefault();
                            document.getElementById(`src-${m[1]}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
                        }}
                    >
                        {m[1]}
                    </Badge>
                );
            })}
        </Text>
    );
}

function Excerpt({ text, limit = 320 }: { text: string; limit?: number }) {
    const [open, setOpen] = useState(false);
    const long = text.length > limit;
    return (
        <Box>
            <Text fontSize="sm" color="fg.muted" whiteSpace="pre-wrap">
                {open || !long ? text : text.slice(0, limit) + '…'}
            </Text>
            {long && (
                <Button variant="plain" size="xs" px="0" color="blue.fg" onClick={() => setOpen(o => !o)}>
                    {open ? 'Свернуть' : 'Показать полностью'}
                </Button>
            )}
        </Box>
    );
}

function SourceTitle({ source }: { source: Source }): ReactNode {
    return (
        <HStack gap="2" wrap="wrap">
            <Badge colorPalette={source.source_type === 'external' ? 'purple' : 'blue'} variant="subtle">
                {source.source_type === 'external' ? 'внешний' : 'локальный'}
            </Badge>
            <Text fontFamily="mono" fontSize="sm" fontWeight="semibold">
                {source.doc_id}
            </Text>
            {source.title && source.title !== source.doc_id && (
                <Text fontSize="sm" color="fg.muted">
                    {source.title}
                </Text>
            )}
            {source.url && (
                <Link href={source.url} target="_blank" fontSize="sm" color="blue.fg">
                    открыть <LuExternalLink />
                </Link>
            )}
        </HStack>
    );
}

export function AskPage({ health }: { health: Health | null }) {
    const [question, setQuestion] = useState('');
    const [mode, setMode] = useState<AskMode>('local_only');
    const [retriever, setRetriever] = useState<RetrieverKind>('');
    const [topK, setTopK] = useState(5);
    const [noCache, setNoCache] = useState(false);
    const [loading, setLoading] = useState(false);
    const [result, setResult] = useState<AskResult | null>(null);
    const [asked, setAsked] = useState('');

    const submit = () => {
        const q = question.trim();
        if (!q || loading) return;
        setLoading(true);
        api.ask({ question: q, mode, top_k: topK, retriever: retriever || undefined, no_cache: noCache || undefined })
            .then(r => {
                setResult(r);
                setAsked(q);
            })
            .catch(showError)
            .finally(() => setLoading(false));
    };

    const notReady = health !== null && !health.index_ready;

    return (
        <Stack gap="5">
            <Card.Root>
                <Card.Body>
                    <Stack gap="4">
                        <Textarea
                            value={question}
                            onChange={e => setQuestion(e.target.value)}
                            onKeyDown={e => {
                                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) submit();
                            }}
                            placeholder="Задайте вопрос по документам… (Ctrl+Enter — отправить)"
                            rows={3}
                            autoresize
                            fontSize="md"
                        />
                        <Flex gap="4" wrap="wrap" align="flex-end">
                            <Field.Root width="auto">
                                <Field.Label fontSize="xs">Режим</Field.Label>
                                <NativeSelect.Root size="sm" width="64">
                                    <NativeSelect.Field value={mode} onChange={e => setMode(e.target.value as AskMode)}>
                                        <option value="local_only">Только документы</option>
                                        <option value="local_plus_external">Документы + Википедия</option>
                                    </NativeSelect.Field>
                                    <NativeSelect.Indicator />
                                </NativeSelect.Root>
                            </Field.Root>
                            <Field.Root width="auto">
                                <Field.Label fontSize="xs">Поиск</Field.Label>
                                <NativeSelect.Root size="sm" width="56">
                                    <NativeSelect.Field value={retriever} onChange={e => setRetriever(e.target.value)}>
                                        <option value="">По умолчанию ({health?.retriever ?? '…'})</option>
                                        {health?.components?.retrieval.status === 'ok' && health.components.retrieval.methods
                                            ? health.components.retrieval.methods.map(m => <option key={m} value={m}>{m}</option>)
                                            : <>
                                                <option value="bm25">BM25 (baseline)</option>
                                                <option value="semantic">Семантический</option>
                                                <option value="hybrid">Гибридный</option>
                                            </>}
                                    </NativeSelect.Field>
                                    <NativeSelect.Indicator />
                                </NativeSelect.Root>
                            </Field.Root>
                            <Field.Root width="auto">
                                <Field.Label fontSize="xs">top_k</Field.Label>
                                <Input
                                    size="sm"
                                    width="20"
                                    type="number"
                                    min={1}
                                    max={50}
                                    value={topK}
                                    onChange={e => setTopK(Math.max(1, Math.min(50, Number(e.target.value) || 5)))}
                                />
                            </Field.Root>
                            <Checkbox.Root size="sm" checked={noCache} onCheckedChange={e => setNoCache(!!e.checked)} mb="1.5">
                                <Checkbox.HiddenInput />
                                <Checkbox.Control />
                                <Checkbox.Label>без кэша</Checkbox.Label>
                            </Checkbox.Root>
                            <Box flex="1" />
                            <Button onClick={submit} loading={loading} disabled={!question.trim() || notReady} colorPalette="blue">
                                <LuSearch /> Спросить
                            </Button>
                        </Flex>
                        {notReady && (
                            <Alert.Root status="warning" size="sm">
                                <Alert.Indicator />
                                <Alert.Title>
                                    Индекс ещё не построен — откройте вкладку «Индекс» и нажмите «Переиндексировать».
                                </Alert.Title>
                            </Alert.Root>
                        )}
                    </Stack>
                </Card.Body>
            </Card.Root>

            {result && (
                <>
                    <Card.Root>
                        <Card.Header pb="2">
                            <Flex gap="2" wrap="wrap" align="center">
                                <Badge size="lg" colorPalette={STATUS_VIEW[result.status].color}>
                                    {STATUS_VIEW[result.status].label}
                                </Badge>
                                <Badge colorPalette={EXTERNAL_VIEW[result.external_source.status].color} variant="subtle"
                                       title={result.external_source.message ?? ''}>
                                    {EXTERNAL_VIEW[result.external_source.status].label}
                                    {result.external_source.used ? ' (использована)' : ''}
                                </Badge>
                                <Box flex="1" />
                                <Text fontSize="xs" color="fg.subtle">
                                    поиск: {result.retriever || '—'} · генерация: {result.generator || '—'} · {result.latency_ms} мс
                                    {result.cached ? ' · из кэша' : ''}
                                </Text>
                            </Flex>
                            <Text fontSize="sm" color="fg.muted" mt="2">
                                {asked}
                            </Text>
                        </Card.Header>
                        <Card.Body pt="2">
                            {result.status === 'error' ? (
                                <Alert.Root status="error">
                                    <Alert.Indicator />
                                    <Alert.Content>
                                        <Alert.Title>Технический сбой</Alert.Title>
                                        <Alert.Description>{result.error_message}</Alert.Description>
                                    </Alert.Content>
                                </Alert.Root>
                            ) : (
                                <AnswerText text={result.answer} sources={result.sources} />
                            )}
                        </Card.Body>
                    </Card.Root>

                    {result.sources.length > 0 && (
                        <Stack gap="3">
                            <Heading size="md">Источники ({result.sources.length})</Heading>
                            {result.sources.map((s, i) => (
                                <Card.Root key={i} id={`src-${i + 1}`} size="sm">
                                    <Card.Body>
                                        <Stack gap="2">
                                            <HStack gap="2">
                                                <Badge variant="solid" colorPalette={s.source_type === 'external' ? 'purple' : 'blue'}>
                                                    {i + 1}
                                                </Badge>
                                                <SourceTitle source={s} />
                                            </HStack>
                                            <Excerpt text={s.excerpt} />
                                        </Stack>
                                    </Card.Body>
                                </Card.Root>
                            ))}
                        </Stack>
                    )}

                    <Stack gap="3">
                        <Heading size="md">Найденные кандидаты — retrieved ({result.retrieved.length})</Heading>
                        <Table.ScrollArea borderWidth="1px" rounded="md" bg="bg">
                            <Table.Root size="sm">
                                <Table.Header>
                                    <Table.Row>
                                        <Table.ColumnHeader width="12">#</Table.ColumnHeader>
                                        <Table.ColumnHeader>Документ</Table.ColumnHeader>
                                        <Table.ColumnHeader width="24" textAlign="end">score</Table.ColumnHeader>
                                    </Table.Row>
                                </Table.Header>
                                <Table.Body>
                                    {result.retrieved.map(r => (
                                        <Table.Row key={`${r.source_type}-${r.doc_id}-${r.rank}`}>
                                            <Table.Cell verticalAlign="top">{r.rank}</Table.Cell>
                                            <Table.Cell>
                                                <Stack gap="1">
                                                    <SourceTitle source={r} />
                                                    <Excerpt text={r.excerpt} limit={200} />
                                                </Stack>
                                            </Table.Cell>
                                            <Table.Cell verticalAlign="top" textAlign="end" fontVariantNumeric="tabular-nums">
                                                {r.score.toFixed(4)}
                                            </Table.Cell>
                                        </Table.Row>
                                    ))}
                                </Table.Body>
                            </Table.Root>
                        </Table.ScrollArea>
                    </Stack>
                </>
            )}
        </Stack>
    );
}
